#!/usr/bin/env python3
"""The Victors board — self-hosted replacement for the old Boards2Go board.

Flask + SQLite. Threaded messages, handles, subject-only posts, image embeds,
search, admin tools. Run locally:

    pip install -r requirements.txt
    python app.py            # http://localhost:8080

Production:  gunicorn -b 0.0.0.0:8080 app:app
Data lives in $DATA_DIR/board.db (default ./data/board.db).
The FIRST account registered automatically becomes an admin.
"""

import hashlib
import json
import math
import os
import random
import re
import sqlite3
import secrets
import threading
import time
from collections import deque
from datetime import datetime, timedelta, timezone
from functools import wraps
from pathlib import Path
from zoneinfo import ZoneInfo

from flask import (Flask, abort, flash, g, redirect, render_template, request,
                   send_file, send_from_directory, session, url_for)
from markupsafe import Markup, escape
from werkzeug.middleware.proxy_fix import ProxyFix
from werkzeug.security import check_password_hash, generate_password_hash

APP_DIR = Path(__file__).resolve().parent
DATA_DIR = Path(os.environ.get("DATA_DIR", APP_DIR / "data"))
DATA_DIR.mkdir(parents=True, exist_ok=True)
DB_PATH = DATA_DIR / "board.db"
HANDLE_RE = r"[A-Za-z0-9_ .@&'-]{2,30}"   # the old board allowed LS&Play
BACKUP_DIR = DATA_DIR / "backups"
BACKUP_KEEP = 7   # nightly database snapshots kept on disk
SECRET_FILE = DATA_DIR / "secret_key"

THREADS_PER_PAGE = 80
BOARDS = ("main", "scores", "cards")
BOARD_LABELS = {"scores": "Scores", "cards": "Cards"}
# what an introduction thread's subject tends to say; the admin sweep uses it
INTRO_RE = re.compile(r"\b(intro|introduc\w*|re-?intro\w*|lurker|hello|hi there|salutations|"
                      r"new here|new guy|newbie|long[- ]time|about me|who i am)\b", re.IGNORECASE)
BOARD_TZ = ZoneInfo(os.environ.get("BOARD_TZ", "America/Detroit"))


def now_utc_iso():
    """Timestamps are stored as naive UTC; displayed in the board timezone."""
    return datetime.now(timezone.utc).replace(tzinfo=None).isoformat(timespec="seconds")


def client_ip():
    """The visitor's real address: Cloudflare fronts the site and supplies it
    in CF-Connecting-IP; remote_addr is just the relay."""
    return request.headers.get("CF-Connecting-IP") or request.remote_addr

UPLOAD_DIR = DATA_DIR / "uploads"
UPLOAD_DIR.mkdir(exist_ok=True)
ALLOWED_IMAGE_EXT = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".heic", ".heif"}
# iPhone photos arrive as HEIC, which no browser shows; Pillow reads them
# through this plugin and the upload is saved as a JPEG like any photo
try:
    from pillow_heif import register_heif_opener
    register_heif_opener()
    HEIF_OK = True
except ImportError:
    HEIF_OK = False
ALLOWED_VIDEO_EXT = {".mp4", ".mov", ".webm"}
# Voice memos. Only .mp3 is accepted because the browser encodes to MP3
# before it uploads — iPhones and Android phones record different formats
# and Android's does not play back on an iPhone, so the recorder settles
# that on the way out rather than leaving half the board in silence.
ALLOWED_AUDIO_EXT = {".mp3"}
VOICE_SECONDS = 120                  # hard cap on a memo
VOICE_CAP = 3 * 1024 * 1024          # ~10x what two minutes should weigh

app = Flask(__name__)
# behind Render's proxy: trust X-Forwarded-For so remote_addr is the real client
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)
app.config["MAX_CONTENT_LENGTH"] = 100 * 1024 * 1024  # upload cap (videos)
LOCAL_VIDEO_CAP = 16 * 1024 * 1024  # fallback cap when hosting clips ourselves

# with Streamable credentials set, video uploads forward there instead of disk
STREAMABLE_EMAIL = os.environ.get("STREAMABLE_EMAIL")
STREAMABLE_PASSWORD = os.environ.get("STREAMABLE_PASSWORD")

# Feedback from Settings goes to one of two inboxes.
ADMIN_EMAIL = "victardgoblue@gmail.com"   # mods: complaints, registration, politics
BUILDER_EMAIL = "nccoston@gmail.com"      # the builder: bugs, features, how it works
app.config["PERMANENT_SESSION_LIFETIME"] = timedelta(days=365)  # stay logged in

# Static files and uploads cache for 30 days in browsers AND on Cloudflare's
# edge, which fronts the site — repeat views stop costing Render bandwidth.
# Safe because uploads have immutable random names, and every static URL
# carries ?v=<boot time>, so each deploy busts the cache by itself.
app.config["SEND_FILE_MAX_AGE_DEFAULT"] = timedelta(days=30)
ASSET_VERSION = int(time.time())   # the boot stamp on every static URL; also how a deploy is confirmed from outside


@app.url_defaults
def _version_static_urls(endpoint, values):
    if endpoint == "static":
        values.setdefault("v", ASSET_VERSION)
if os.environ.get("SECRET_KEY"):
    app.secret_key = os.environ["SECRET_KEY"]
else:
    if not SECRET_FILE.exists():
        SECRET_FILE.write_text(secrets.token_hex(32))
    app.secret_key = SECRET_FILE.read_text().strip()

DEFAULT_SETTINGS = {
    "site_title": "The Victors",
    "registration_open": "1",
    "hof_threshold": "5",
    # Chris's idea: the chat is for people who post. Accounts made just to
    # get into the room wait until they've put this many posts on the board,
    # or answer a lore question, or get let in by an admin.
    "chat_min_posts": "100",
    # and this many days since the account was made: time can't be ground out
    "chat_min_days": "30",
    # the intro megathread, by message number: newcomers reply in it before
    # an admin lets them in. Blank, and the page says to start a thread.
    "chat_intro_id": "",
    # when the room is open: "always", a UTC time it closes at, or "" for closed
    "chat_open_until": "always",
    # one question per line: the question, then every accepted answer,
    # separated by |. Blank means no quiz; the count and the admins remain.
    "chat_lore": "Who was the Indiana guy who hosted an old version of the board? | Peegs",
    "podcast_channel_id": "UCHqmAEJVsfJizpN8wHLI05Q",
    # Blue By Ninety hosts several shows; only this one is ours
    "podcast_title_filter": "Michigan Weekly",
    # danny asked for a clock on it, Nikos said sure. Blank the date to
    # take it down; it takes itself down a week after it runs out.
    "countdown_at": "2027-04-09",
    "countdown_label": "Probation ends",
    "header_html": (
        "<b>Rules:</b>"
        "<ol>"
        "<li><b>No porno.</b></li>"
        "<li><b>Please use a \"*\" or \"nm\" in the subject line to denote "
        "topic only posts.</b></li>"
        "<li><b>Any post or attempt to take things \"off the board\" will result "
        "in a ban. Do not use other poster's real names or personal info.</b></li>"
        "<li><b>Don't be a Tom Izzo.</b></li>"
        "</ol>"
        "<p><b>Admins</b> - Rich, BBA, Nikos<br>"
        "<b>Ceremonial Moderator</b> - the wino<br>"
        "<b>Honorary Moderators</b> - BigLake, Blue Man</p>"
    ),
    "links_html": '<a href="/links">Links</a>',
}


# ----------------------------------------------------------------- database

def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DB_PATH)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
        # readers keep reading while a post is being written (see init_db)
        g.db.execute("PRAGMA synchronous = NORMAL")
        g.db.execute("PRAGMA busy_timeout = 10000")
    return g.db


@app.teardown_appcontext
def close_db(_exc):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    db = sqlite3.connect(DB_PATH)
    # write-ahead logging: a post no longer locks out everyone reading the
    # board, which matters on game day. Persists on the database file.
    db.execute("PRAGMA journal_mode = WAL")
    db.executescript((APP_DIR / "schema.sql").read_text())
    # migrations for databases created before a column existed
    for migration in ("ALTER TABLE messages ADD COLUMN edited_at TEXT",
                      "ALTER TABLE messages ADD COLUMN ip_address TEXT",
                      "ALTER TABLE messages ADD COLUMN board TEXT NOT NULL DEFAULT 'main'",
                      "ALTER TABLE messages ADD COLUMN pinned INTEGER NOT NULL DEFAULT 0",
                      "ALTER TABLE users ADD COLUMN session_token TEXT",
                      "ALTER TABLE messages ADD COLUMN hof_at TEXT",
                      "ALTER TABLE messages ADD COLUMN image_size TEXT",
                      "ALTER TABLE games ADD COLUMN kickoff_at TEXT",
                      "ALTER TABLE games ADD COLUMN network TEXT",
                      "ALTER TABLE bowl_scores ADD COLUMN opens INTEGER NOT NULL DEFAULT 0",
                      "ALTER TABLE bowl_scores ADD COLUMN first_at TEXT",
                      "ALTER TABLE bowl_scores ADD COLUMN last_at TEXT",
                      "ALTER TABLE traffic ADD COLUMN member_uniques INTEGER NOT NULL DEFAULT 0",
                      "ALTER TABLE traffic_visitors ADD COLUMN member INTEGER NOT NULL DEFAULT 0",
                      "ALTER TABLE traffic ADD COLUMN member_accounts INTEGER NOT NULL DEFAULT 0",
                      "ALTER TABLE traffic ADD COLUMN robots INTEGER NOT NULL DEFAULT 0",
                      "ALTER TABLE messages ADD COLUMN alias TEXT",
                      "ALTER TABLE polls ADD COLUMN multi INTEGER NOT NULL DEFAULT 0",
                      "ALTER TABLE polls ADD COLUMN tally TEXT NOT NULL DEFAULT 'ballot'",
                      "ALTER TABLE users ADD COLUMN replies_on INTEGER NOT NULL DEFAULT 0",
                      "ALTER TABLE users ADD COLUMN chat_ok INTEGER NOT NULL DEFAULT 0",
                      "ALTER TABLE messages ADD COLUMN chat_only INTEGER NOT NULL DEFAULT 0",
                      "ALTER TABLE messages ADD COLUMN crosspost_url TEXT"):
        try:
            db.execute(migration)
        except sqlite3.OperationalError:
            pass  # column already there
    db.execute("CREATE INDEX IF NOT EXISTS idx_messages_user ON messages(user_id)")
    db.execute("INSERT OR IGNORE INTO users (handle, password_hash, created_at)"
               " VALUES ('Skeeps', '!', ?)", (now_utc_iso(),))
    for key, value in DEFAULT_SETTINGS.items():
        db.execute("INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)",
                   (key, value))
    db.commit()
    db.close()


def get_setting(key):
    row = get_db().execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else DEFAULT_SETTINGS.get(key, "")


def set_setting(key, value):
    db = get_db()
    db.execute("INSERT INTO settings (key, value) VALUES (?, ?) "
               "ON CONFLICT(key) DO UPDATE SET value = excluded.value", (key, value))
    db.commit()


# --------------------------------------------------------------- auth utils

def current_user():
    uid = session.get("user_id")
    if uid is None:
        return None
    row = get_db().execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone()
    if row is None:
        return None
    # a rotated session_token (set on password reset) invalidates any session
    # that doesn't carry the current one — kicks stale logins immediately
    if row["session_token"] and session.get("token") != row["session_token"]:
        return None
    return row


def login_required(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        user = current_user()
        if user is None:
            flash("Please log in first.")
            return redirect(url_for("login", next=request.path))
        if user["is_banned"]:
            session.clear()
            flash("This account is banned.")
            return redirect(url_for("index", board_name="main"))
        return f(*args, **kwargs)
    return wrapper


def admin_required(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        user = current_user()
        if user is None or not user["is_admin"]:
            abort(403)
        return f(*args, **kwargs)
    return wrapper


def chat_min_posts():
    try:
        return max(0, int(get_setting("chat_min_posts") or 0))
    except ValueError:
        return 0


def chat_min_days():
    try:
        return max(0, int(get_setting("chat_min_days") or 0))
    except ValueError:
        return 0


def member_days(user):
    """Whole days since the account was made."""
    try:
        made = datetime.fromisoformat(user["created_at"])
    except (TypeError, ValueError):
        return 0
    if made.tzinfo is None:
        made = made.replace(tzinfo=timezone.utc)
    return max(0, (datetime.now(timezone.utc) - made).days)


def post_count(db, user):
    return db.execute("SELECT COUNT(*) c FROM messages WHERE user_id = ?",
                      (user["id"],)).fetchone()["c"]


def chat_gaps(user):
    """(posts short, days short) before the chat opens to this member;
    (0, 0) when it's open. Admins are never short, nor is anyone an admin
    let in or who answered a lore question."""
    if user["is_admin"] or user["chat_ok"]:
        return 0, 0
    need, age = chat_min_posts(), chat_min_days()
    posts = max(0, need - post_count(get_db(), user)) if need else 0
    days = max(0, age - member_days(user)) if age else 0
    return posts, days


def chat_short(user):
    return any(chat_gaps(user))


def sees_chat_only():
    """Whether this request's visitor may see threads marked chat-only:
    a member the room is open to. Worked out once per request."""
    if not hasattr(g, "_sees_chat_only"):
        u = current_user()
        g._sees_chat_only = bool(u and not chat_short(u))
    return g._sees_chat_only


def hidden(alias=""):
    """SQL to tack onto a WHERE: keeps chat-only threads out of a listing
    for anyone the room isn't open to; empty for those it is."""
    return "" if sees_chat_only() else " AND COALESCE(%schat_only, 0) = 0" % alias


def lore_questions():
    """[(question, [answers])] from the setting, one per line."""
    out = []
    for line in (get_setting("chat_lore") or "").splitlines():
        parts = [p.strip() for p in line.split("|")]
        if len(parts) >= 2 and parts[0] and any(parts[1:]):
            out.append((parts[0], [a for a in parts[1:] if a]))
    return out


def _lore_norm(text):
    return re.sub(r"[^a-z0-9]", "", (text or "").lower())


def lore_pick():
    """A question for the page: (index, question), or None without a quiz."""
    qs = lore_questions()
    if not qs:
        return None
    i = random.randrange(len(qs))
    return i, qs[i][0]


LORE_TRIES = {}            # user id -> [monotonic times of wrong answers]
LORE_MAX = 5               # wrong answers an hour before the quiz waits
LORE_WINDOW = 3600


# The room keeps hours. An admin opens it for a stretch (an hour, an
# evening, always) and it shuts itself when the stretch is up; shut, it is
# gone: the lines, the tweets, the voice room. The board asked for this
# the night Dickert was hired ("kill it full time, but open it for select
# periods"). Admins can always walk in, which is how it gets opened.
CHAT_WAS_OPEN = [None]


def chat_until():
    """None when the room is shut; "always"; or the time it shuts."""
    v = (get_setting("chat_open_until") or "").strip()
    if v == "always":
        return "always"
    try:
        t = datetime.fromisoformat(v)
    except ValueError:
        return None
    if t.tzinfo is None:
        t = t.replace(tzinfo=timezone.utc)
    return t if datetime.now(timezone.utc) < t else None


def chat_till_words(until):
    """'11:00 PM' (or 'Sat 11:00 PM' when it isn't today) for a closing time."""
    if until in (None, "always"):
        return None
    local = until.astimezone(BOARD_TZ)
    today = datetime.now(timezone.utc).astimezone(BOARD_TZ).date()
    return local.strftime("%-I:%M %p" if local.date() == today else "%a %-I:%M %p")


def chat_empty():
    """Shut means gone: every line, every unfolded tweet, the voice room."""
    with CHAT_LOCK:
        CHAT_MESSAGES.clear()
        CHAT_EMBEDS.clear()
        CHAT_EPOCH[0] += 1
        VOICE_PEERS.clear()
        VOICE_OPEN["on"] = False
        VOICE_EPOCH[0] += 1


def chat_is_open():
    """Whether the room is open now; empties it once as it shuts."""
    is_open = chat_until() is not None
    if CHAT_WAS_OPEN[0] and not is_open:
        chat_empty()
    CHAT_WAS_OPEN[0] = is_open
    return is_open


def chat_required(f):
    """Logged in, the room open, and enough of a poster for it. The page
    itself says how far off they are; the JSON routes just refuse."""
    @wraps(f)
    @login_required
    def wrapper(*args, **kwargs):
        if not chat_is_open() and not current_user()["is_admin"]:
            if request.path == "/chat":
                return render_template("chat_closed.html", shut=True), 403
            return {"closed": True}, 403
        short = chat_short(current_user())
        if short:
            if request.path == "/chat":
                u = current_user()
                tries = [t for t in LORE_TRIES.get(u["id"], []) if time.monotonic() - t < LORE_WINDOW]
                posts_short, days_short = chat_gaps(u)
                intro = get_setting("chat_intro_id") or ""
                return render_template("chat_closed.html", need=chat_min_posts(),
                                       need_days=chat_min_days(), posts_short=posts_short,
                                       days_short=days_short, lore=lore_pick(),
                                       intro_id=int(intro) if intro.isdigit() else None,
                                       waiting=len(tries) >= LORE_MAX), 403
            abort(403)
        return f(*args, **kwargs)
    return wrapper


@app.route("/chat/lore", methods=["POST"])
@login_required
def chat_lore():
    """One answer to one lore question. Right, and the room is theirs for
    good; wrong, and the page deals another question. Five wrong in an hour
    and the quiz waits."""
    u = current_user()
    if not chat_short(u):
        return redirect(url_for("chat"))
    now = time.monotonic()
    tries = [t for t in LORE_TRIES.get(u["id"], []) if now - t < LORE_WINDOW]
    if len(tries) >= LORE_MAX:
        return redirect(url_for("chat"))
    qs = lore_questions()
    i = request.form.get("q", type=int)
    answer = _lore_norm(request.form.get("answer", ""))
    if qs and i is not None and 0 <= i < len(qs) and answer and \
            answer in {_lore_norm(a) for a in qs[i][1]}:
        db = get_db()
        db.execute("UPDATE users SET chat_ok = 1 WHERE id = ?", (u["id"],))
        db.commit()
        LORE_TRIES.pop(u["id"], None)
        flash("That's the one. Welcome in.", "goblue")
        return redirect(url_for("chat"))
    tries.append(now)
    LORE_TRIES[u["id"]] = tries
    if len(LORE_TRIES) > 5000:
        LORE_TRIES.clear()
    flash("Nope.")
    return redirect(url_for("chat"))


# ---------------------------------------------------------- template helpers

import postmarkup
import links as linkpage
from postmarkup import render_post, resolve_gif_pages
import crosspost

# Keeping the lights on, all optional and all off until the environment says
# otherwise: a tip page in the footer, an Amazon affiliate tag on members'
# Amazon links, a ticket-exchange link on the week line.
TIP_URL = os.environ.get("KOFI_URL") or os.environ.get("TIP_URL")
AMAZON_TAG = os.environ.get("AMAZON_ASSOCIATE_TAG") or os.environ.get("AMAZON_TAG")
TICKETS_URL = os.environ.get("TICKETS_AFFILIATE_URL") or os.environ.get("TICKETS_URL")
TICKETS_NAME = os.environ.get("TICKETS_PROGRAM_NAME")
postmarkup.AMAZON_TAG = AMAZON_TAG
from stadiums import load as load_stadiums


@app.template_filter("poster")
def poster(row):
    """The byline name. Usually the handle. For an alias post it's the
    alias, marked so a tap reveals who — the real handle rides along in the
    markup, so it's there for everyone, always. Either way the member is in
    data-author, for anyone reading the page as data."""
    keys = row.keys() if hasattr(row, "keys") else ()
    alias = row["alias"] if "alias" in keys else None
    real = escape(row["author_name"])
    if not alias:
        return Markup(f'<b class="poster" data-author="{real}">{real}</b>')
    return Markup(f'<b class="poster alias" data-author="{real}" data-real="{real}"'
                  f' tabindex="0" title="alias — tap to see who">{escape(alias)}</b>')


@app.template_filter("poster_link")
def poster_link(row):
    """The byline name on a post's own page: the handle links to everything
    that member wrote. An alias stays an alias, and the name a tap reveals
    is the link."""
    keys = row.keys() if hasattr(row, "keys") else ()
    alias = row["alias"] if "alias" in keys else None
    real = escape(row["author_name"])
    href = escape(url_for("search", by=row["author_name"]))
    if not alias:
        return Markup(f'<a class="poster-link" href="{href}"><b class="poster" data-author="{real}">{real}</b></a>')
    return Markup(f'<b class="poster alias" data-author="{real}" data-real="{real}"'
                  f' tabindex="0" title="alias — tap to see who">{escape(alias)}</b>')


@app.template_filter("isoz")
def isoz(iso):
    """Stored naive-UTC timestamp -> an unambiguous value for <time datetime>."""
    if not iso:
        return ""
    try:
        dt = datetime.fromisoformat(iso)
    except ValueError:
        return iso
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# Aliases are the old board's costume tradition (Obitman, Capt. Louis
# Renault), brought back with one difference: anyone can tap the name and
# see who's under it. The rules below are what keep a costume from being a
# mask — no alias may be, or look like, a member's handle.
ALIAS_RESERVED = {"admin", "administrator", "moderator", "mod", "skeeps",
                  "anonymous", "anon", "guest", "system",
                  # the two handles of a former poster the board would
                  # rather not see in costume — by the admin's ruling
                  "beer", "guns"}


def _lookalike(s):
    """Fold the tricks: case, spacing, punctuation, and the digit/letter
    swaps that make 'R1ch' read as Rich."""
    s = re.sub(r"[^a-z0-9]", "", s.lower())
    return s.translate(str.maketrans({"1": "l", "i": "l", "0": "o",
                                      "5": "s", "3": "e", "4": "a"}))


def clean_alias(raw, user, db):
    """-> (alias or None, error or None). Empty or own handle means no alias."""
    alias = re.sub(r"\s+", " ", (raw or "")).strip()
    if not alias or alias.lower() == user["handle"].lower():
        return None, None
    if not re.fullmatch(HANDLE_RE, alias):
        return None, "An alias is 2–30 characters: letters, numbers, spaces, and . _ - & ' @"
    folded = _lookalike(alias)
    if folded in {_lookalike(w) for w in ALIAS_RESERVED}:
        return None, "That alias is reserved."
    for row in db.execute("SELECT handle FROM users"):
        if _lookalike(row["handle"]) == folded:
            return None, "An alias can't be a member's handle or look like one."
    return alias, None


@app.template_filter("logday")
def logday(day):
    """'2026-09-21' -> 'Monday, September 21' for the running log."""
    try:
        d = datetime.strptime(day, "%Y-%m-%d")
    except (TypeError, ValueError):
        return day
    return d.strftime("%A, %B ") + str(d.day)


@app.template_filter("boardtime")
def boardtime(iso):
    """Stored UTC timestamp -> 'July 31, 2026 at 07:55:25 PM' in board time."""
    if not iso:
        return ""
    try:
        dt = datetime.fromisoformat(iso)
    except ValueError:
        return iso
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    dt = dt.astimezone(BOARD_TZ)
    out = dt.strftime("%B %d, %Y at %I:%M:%S %p")
    return re.sub(r" 0(\d,)", r" \1", out)  # strip leading zero on day


@app.template_filter("boarddate")
def boarddate(iso):
    """Date only — 'August 3, 2026' — for dense tables."""
    if not iso:
        return ""
    try:
        dt = datetime.fromisoformat(iso)
    except ValueError:
        return iso
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    out = dt.astimezone(BOARD_TZ).strftime("%B %d, %Y")
    return re.sub(r" 0(\d,)", r" \1", out)


@app.template_filter("boardago")
def boardago(iso):
    """'20 minutes ago' — for tables where recency is the whole point."""
    if not iso:
        return "never"
    try:
        dt = datetime.fromisoformat(iso)
    except ValueError:
        return iso
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    secs = (datetime.now(timezone.utc) - dt).total_seconds()
    if secs < 90:
        return "just now"
    for size, name in ((60, "minute"), (3600, "hour"), (86400, "day")):
        n = int(secs // size)
        if n < (60 if size == 60 else 24 if size == 3600 else 14):
            return "%d %s%s ago" % (n, name, "" if n == 1 else "s")
    return boarddate(iso)


@app.template_filter("rendertext")
def rendertext(text):
    """Render a post body: safe-HTML subset, auto-linked URLs, newlines kept."""
    return Markup(render_post(text))


FLAG_FILE = APP_DIR / "static" / "goblu-banner.gif"   # waving M, game day only
SONG_FILE = APP_DIR / "static" / "victors.mp3"        # fight song, game day only


def board_countdown():
    """The header clock: a date, a label, and the seconds left to it.

    The browser does the ticking, but the remaining time is worked out here
    so it does not matter what a member's device thinks the time is.
    """
    raw = (get_setting("countdown_at") or "").strip()
    if not raw:
        return None
    try:
        when = datetime.fromisoformat(raw)
    except ValueError:
        return None
    if when.tzinfo is None:               # a bare date means midnight, board time
        when = when.replace(tzinfo=BOARD_TZ)
    left = (when - datetime.now(timezone.utc)).total_seconds()
    if left < -7 * 86400:                 # a week after it lands, it goes away
        return None
    return {"label": (get_setting("countdown_label") or "").strip(),
            "seconds": int(left),
            "when": when.strftime("%B %-d, %Y").replace(" 0", " ")}


def board_sign():
    """The workplace sign, Damaniac's idea: days since our last humiliation.
    An admin sets the date and what it was; the board counts up, board time,
    and an admin resets it when the next one lands."""
    raw = (get_setting("humiliation_at") or "").strip()
    if not raw:
        return None
    try:
        since = datetime.fromisoformat(raw).date()
    except ValueError:
        return None
    today = datetime.now(timezone.utc).astimezone(BOARD_TZ).date()
    days = (today - since).days
    if days < 0:
        return None
    return {"days": days, "what": (get_setting("humiliation_what") or "").strip(),
            "since": since.strftime("%B %-d, %Y")}


# Replies to you that you haven't opened, from the last week. The board
# already knows what each member has read (message_reads, cross-device), so
# "unread reply to my post" is a query, not a notification system. A week,
# because read marks for old posts age out and a regular's history would
# otherwise read as hundreds unread on day one.
REPLIES_WINDOW_DAYS = 7


def _replies_since():
    return (datetime.now(timezone.utc) - timedelta(days=REPLIES_WINDOW_DAYS)) \
        .replace(tzinfo=None).isoformat(timespec="seconds")


_UNREAD_REPLIES_SQL = """
    FROM messages r JOIN messages p ON p.id = r.parent_id
    WHERE p.user_id = ? AND (r.user_id IS NULL OR r.user_id != ?)
      AND r.created_at >= ?
      AND NOT EXISTS (SELECT 1 FROM message_reads m
                      WHERE m.user_id = ? AND m.message_id = r.id)"""


def unread_reply_count(db, u):
    # on the account, not the device: flip it once, it's on wherever you log in
    if not u or not u["replies_on"]:
        return 0
    return db.execute("SELECT COUNT(*) c" + _UNREAD_REPLIES_SQL,
                      (u["id"], u["id"], _replies_since(), u["id"])).fetchone()["c"]


def unread_replies(db, u):
    return db.execute(
        "SELECT r.id, r.subject, r.author_name, r.alias, r.created_at,"
        " p.id AS parent_id, p.subject AS parent_subject" + _UNREAD_REPLIES_SQL +
        " ORDER BY r.created_at DESC, r.id DESC LIMIT 200",
        (u["id"], u["id"], _replies_since(), u["id"])).fetchall()


@app.route("/replies")
@login_required
def replies():
    db = get_db()
    return render_template("replies.html", replies=unread_replies(db, current_user()))


@app.route("/settings/replies", methods=["POST"])
@login_required
def settings_replies():
    db = get_db()
    db.execute("UPDATE users SET replies_on = ? WHERE id = ?",
               (1 if request.form.get("on") == "1" else 0, current_user()["id"]))
    db.commit()
    return {"ok": True}


@app.route("/replies/seen", methods=["POST"])
@login_required
def replies_seen():
    """Mark every listed reply read without opening each one."""
    db = get_db()
    u = current_user()
    db.executemany("INSERT OR IGNORE INTO message_reads (user_id, message_id) VALUES (?, ?)",
                   [(u["id"], r["id"]) for r in unread_replies(db, u)])
    db.commit()
    return redirect(url_for("replies"))


def kickoff_label(iso, network=None):
    """'Sat 12:30 PM EDT on BTN' from a stored kickoff, or '' without one."""
    if not iso:
        return ""
    try:
        dt = datetime.fromisoformat(iso)
    except ValueError:
        return ""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    dt = dt.astimezone(BOARD_TZ)
    label = dt.strftime("%a %I:%M %p %Z").replace(" 0", " ")
    return f"{label} on {network}" if network else label


@app.context_processor
def inject_globals():
    # a pinned pick 'em carries its kickoff and network, once ESPN has them
    pinned = [dict(r, when=kickoff_label(r["kickoff_at"], r["network"]))
              for r in get_db().execute(
                  "SELECT m.id, m.subject, g.kickoff_at, g.network"
                  " FROM messages m LEFT JOIN games g ON g.message_id = m.id"
                  " WHERE m.pinned = 1" + hidden("m.") + " ORDER BY m.created_at DESC").fetchall()]
    u = current_user()
    return {
        "user": u,
        "unread_replies": unread_reply_count(get_db(), u),
        "site_title": get_setting("site_title"),
        "header_html": get_setting("header_html"),
        "links_html": get_setting("links_html"),
        "countdown": board_countdown(),
        "sign": board_sign(),
        "voice_seconds": VOICE_SECONDS,
        "has_flag": FLAG_FILE.exists(),
        "has_song": SONG_FILE.exists(),
        "pinned_threads": pinned,
        "tip_url": TIP_URL,
        "amazon_tag": postmarkup.AMAZON_TAG,
        "tickets_url": TICKETS_URL,
        "tickets_name": TICKETS_NAME,
        "crosspost_on": crosspost.enabled(),
        "crosspost_name": crosspost.NAME,
        "chat_open": chat_until() is not None,
        "chat_till": chat_till_words(chat_until()),
        "album_year": (album_years() or [None])[0],
    }


def build_tree(rows):
    """rows (any order) -> list of root dicts with nested 'children' lists."""
    nodes = {r["id"]: dict(r, children=[]) for r in rows}
    roots = []
    for node in nodes.values():
        pid = node["parent_id"]
        if pid and pid in nodes:
            nodes[pid]["children"].append(node)
        else:
            roots.append(node)
    # newest replies first, matching the old board
    for node in nodes.values():
        node["children"].sort(key=lambda n: n["created_at"], reverse=True)
    return roots


# ------------------------------------------------------------------ backups
#
# Layered: (1) a gzipped nightly database snapshot on the disk, last
# BACKUP_KEEP kept, taken on the first request of each board day;
# (2) Render's own disk snapshots; (3) the admin "download full backup"
# button, which is the true offsite copy — database plus every photo.

def snapshot_db_to(path):
    """Write a consistent copy of the live database to path (SQLite backup
    API, safe while the board is running). Uses its own connection — the
    backup can never finish from a connection with an open transaction."""
    src = sqlite3.connect(DB_PATH)
    dst = sqlite3.connect(path)
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()


def nightly_snapshot(day):
    BACKUP_DIR.mkdir(exist_ok=True)
    dest = BACKUP_DIR / f"board-{day}.db.gz"
    if not dest.exists():
        import gzip
        import shutil
        tmp = BACKUP_DIR / f".building-{day}.db"
        try:
            snapshot_db_to(tmp)
            with open(tmp, "rb") as src, gzip.open(dest, "wb") as out:
                shutil.copyfileobj(src, out)
        finally:
            tmp.unlink(missing_ok=True)
    keep = sorted(BACKUP_DIR.glob("board-*.db.gz"))
    for old in keep[:-BACKUP_KEEP]:
        old.unlink(missing_ok=True)


REDDIT_SHARE_RE = re.compile(
    r"https?://(?:www\.)?reddit\.com/r/[^/\s]+/s/[A-Za-z0-9]+")


def resolve_reddit_links(text):
    """Reddit's mobile share links (/r/x/s/abc) are redirects; embeds only
    work on the real post URL. Resolve them once at post time, best effort —
    on any failure the original link is kept."""
    if not text or "/s/" not in text:
        return text
    import requests

    def swap(m):
        try:
            r = requests.get(m.group(0), timeout=4, allow_redirects=False,
                             headers={"User-Agent": "Mozilla/5.0"})
            loc = r.headers.get("Location", "")
            if loc.startswith("http") and "/comments/" in loc:
                return loc.split("?")[0]
        except Exception:
            pass
        return m.group(0)

    return REDDIT_SHARE_RE.sub(swap, text)


def user_read_ids(db, u, ids):
    """Which of THESE message ids the member has opened on any device.
    Scoped to the page being rendered — a regular's full read history is
    tens of thousands of rows, and loading it per request added up."""
    ids = list(ids)
    if not u or not ids:
        return set()
    marks = ",".join("?" * len(ids))
    return {r["message_id"] for r in db.execute(
        f"SELECT message_id FROM message_reads WHERE user_id = ?"
        f" AND message_id IN ({marks})", [u["id"]] + ids)}


# ----------------------------------------------------------- traffic counts

UNCOUNTED_PATHS = ("/static", "/uploads", "/chat/messages", "/favicon",
                   "/apple-touch", "/rss", "/mcp", "/robots.txt")

# How long each page takes, kept in memory for /admin/latency, so "is the
# site slow?" gets an answer with numbers in it. (epoch, path, ms, status)
LATENCY = deque(maxlen=3000)
LATENCY_LOCK = threading.Lock()


@app.before_request
def _clock_in():
    g._t0 = time.monotonic()


# ---------------------------------------------------------- blocked addresses
#
# An admin can shut an IP address out of the whole board: every page, the
# feed, the MCP server. The list lives in blocked_ips and is read at most once
# a minute. A logged-in admin always passes, and the login page always
# answers, so an admin on a blocked address can still get in and undo it.

BLOCKED = {"at": -1e9, "ips": frozenset()}
BLOCKED_PAGE = ("<!doctype html><meta charset=\"utf-8\"><title>FUCK YOU</title>"
                "<body style=\"margin:0;min-height:100vh;display:flex;align-items:center;"
                "justify-content:center;background:#000;color:#fff;"
                "font:900 18vw/1 Impact,'Arial Black',sans-serif\">FUCK YOU</body>")


def blocked_ips(fresh=False):
    if fresh or time.monotonic() - BLOCKED["at"] > 60:
        try:
            BLOCKED["ips"] = frozenset(r[0] for r in get_db().execute("SELECT ip FROM blocked_ips"))
        except sqlite3.Error:
            BLOCKED["ips"] = frozenset()
        BLOCKED["at"] = time.monotonic()
    return BLOCKED["ips"]


def clean_ip(raw):
    """An address as the board records it, or None if it isn't one."""
    import ipaddress
    try:
        return str(ipaddress.ip_address((raw or "").strip()))
    except ValueError:
        return None


@app.before_request
def _keep_out():
    if request.path in ("/login", "/healthz"):
        return None
    ip = client_ip()
    if not ip or clean_ip(ip) not in blocked_ips():
        return None
    u = current_user()
    if u is not None and u["is_admin"]:
        return None
    return BLOCKED_PAGE, 403, {"Content-Type": "text/html; charset=utf-8", "Cache-Control": "no-store"}


@app.after_request
def _clock_out(resp):
    t0 = getattr(g, "_t0", None)
    if t0 is not None and not request.path.startswith(("/static", "/uploads",
                                                        "/favicon", "/apple-touch")):
        with LATENCY_LOCK:
            LATENCY.append((time.time(), request.path,
                            round((time.monotonic() - t0) * 1000), resp.status_code))
    return resp


ROBOTS_TXT = """User-agent: *
Crawl-delay: 5
Disallow: /search
Disallow: /chat
Disallow: /admin
Disallow: /login
Disallow: /register
Disallow: /logout
Disallow: /post
Disallow: /edit/
Disallow: /settings
Disallow: /games/
Disallow: /bowl
Disallow: /mcp
"""


@app.route("/robots.txt")
def robots_txt():
    """The board is public and stays that way; this just keeps crawlers out
    of the pages that aren't content — search, forms, the arcade — and asks
    the polite ones to take five seconds between pages."""
    return app.response_class(ROBOTS_TXT, mimetype="text/plain")

# Crawlers announce themselves. A public board with thirty-six thousand
# pages gets walked by search engines, AI scrapers and the odd copyright
# robot, each from a spread of addresses — every one of which used to be a
# "lurker". They're counted, but apart.
BOT_RE = re.compile(
    r"bot|crawl|spider|slurp|scrap|fetch|archive|monitor|uptime|headless|"
    r"python-requests|curl/|wget/|httpclient|facebookexternalhit|preview",
    re.IGNORECASE)


def is_robot(ua):
    return not ua or bool(BOT_RE.search(ua))


@app.before_request
def count_traffic():
    """Counts only. The visitor hash is salted with the day and the app
    secret, so it can't be reversed to an address or linked across days,
    and it's pruned as each day rolls over. The member hash is the same
    idea applied to an account: it says a member visited, never which."""
    if request.method != "GET" or request.path.startswith(UNCOUNTED_PATHS):
        return
    day = datetime.now(timezone.utc).astimezone(BOARD_TZ).strftime("%Y-%m-%d")
    db = get_db()
    new_day = db.execute(
        "INSERT OR IGNORE INTO traffic (day) VALUES (?)", (day,)).rowcount
    if new_day:
        # daily housekeeping: read marks for old messages age out
        cutoff = (datetime.now(timezone.utc) - timedelta(days=60)) \
            .replace(tzinfo=None).isoformat(timespec="seconds")
        db.execute("DELETE FROM message_reads WHERE message_id IN"
                   " (SELECT id FROM messages WHERE created_at < ?)", (cutoff,))
        db.execute("DELETE FROM traffic_members WHERE day != ?", (day,))
    ua = request.user_agent.string
    if is_robot(ua):
        db.execute("UPDATE traffic SET robots = robots + 1 WHERE day = ?", (day,))
        db.commit()
        if new_day:
            try:
                nightly_snapshot(day)
            except Exception:
                pass
        return
    visitor = hashlib.sha256(
        f"{day}|{app.secret_key}|{client_ip()}|{ua}".encode()).hexdigest()[:16]
    db.execute("UPDATE traffic SET pageviews = pageviews + 1 WHERE day = ?", (day,))
    uid = session.get("user_id")
    if uid is not None:
        # one member, however many phones and addresses they had today
        mh = hashlib.sha256(
            f"{day}|{app.secret_key}|member|{uid}".encode()).hexdigest()[:16]
        if db.execute("INSERT OR IGNORE INTO traffic_members (day, member)"
                      " VALUES (?, ?)", (day, mh)).rowcount:
            db.execute("UPDATE traffic SET member_accounts = member_accounts + 1"
                       " WHERE day = ?", (day,))
    # a session cookie is enough to call the device a member's for the day;
    # no account lookup, and the row never learns whose
    member = 1 if uid is not None else 0
    cur = db.execute(
        "INSERT OR IGNORE INTO traffic_visitors (day, visitor, member)"
        " VALUES (?, ?, ?)", (day, visitor, member))
    if cur.rowcount:
        db.execute("UPDATE traffic SET uniques = uniques + 1,"
                   " member_uniques = member_uniques + ? WHERE day = ?",
                   (member, day))
        db.execute("DELETE FROM traffic_visitors WHERE day != ?", (day,))
    elif member:
        # first seen logged out, logged in since: promote the device once
        cur = db.execute("UPDATE traffic_visitors SET member = 1"
                         " WHERE day = ? AND visitor = ? AND member = 0",
                         (day, visitor))
        if cur.rowcount:
            db.execute("UPDATE traffic SET member_uniques = member_uniques + 1"
                       " WHERE day = ?", (day,))
    db.commit()
    if new_day:
        try:
            nightly_snapshot(day)   # after commit: backup needs a quiet db
        except Exception:
            pass   # a failed snapshot must never take down the board


# -------------------------------------------------------------------- pages

# The front page for a reader who isn't logged in is the same page for
# every such reader, and it is the heaviest thing the board builds: five
# hundred lines, a fifth of a second of the one processor. On a news day
# they arrive faster than that (the night Dickert was hired, half of all
# requests waited nine seconds). So that page is built once and handed to
# everyone who asks in the next few seconds. While a fresh one is being
# built the last one keeps going out, so a burst never queues behind the
# build. Members get their own page, read marks and all, as before.
# ANON_PAGE_TTL is the seconds a built page is good for; the host sets it.
# Unset anywhere else (tests, a laptop) there is no cache at all.
ANON_TTL = float(os.environ.get("ANON_PAGE_TTL") or (10 if os.environ.get("RENDER") else 0))
_anon_pages = {}        # (board, page) -> (built at, html, tag)
_anon_busy = set()      # keys being rebuilt right now
_anon_lock = threading.Lock()


def _tag_matches(tag):
    """Whether the asker already holds this tag, in any wrapping a proxy
    gave it (weak, quoted, one of several)."""
    sent = {t.strip().removeprefix("W/").strip('"')
            for t in request.headers.get("If-None-Match", "").split(",")}
    return tag in sent


@app.route("/", defaults={"board_name": "main"})
@app.route("/scores", defaults={"board_name": "scores"})
@app.route("/cards", defaults={"board_name": "cards"})
def index(board_name):
    page = max(1, request.args.get("page", 1, type=int))
    key = None
    if ANON_TTL > 0 and session.get("user_id") is None and not session.get("_flashes"):
        key = (board_name, page)
        now = time.monotonic()
        with _anon_lock:
            hit = _anon_pages.get(key)
            if hit and (now - hit[0] < ANON_TTL or key in _anon_busy):
                return _anon_answer(hit)
            _anon_busy.add(key)
    try:
        html = _index_page(board_name, page)
    finally:
        if key:
            with _anon_lock:
                _anon_busy.discard(key)
    if not key:
        return html
    hit = (time.monotonic(), html, hashlib.sha1(html.encode()).hexdigest()[:16])
    with _anon_lock:
        _anon_pages[key] = hit
        while len(_anon_pages) > 300:       # deep pages a crawler walked
            _anon_pages.pop(min(_anon_pages, key=lambda k: _anon_pages[k][0]))
    return _anon_answer(hit)


def _anon_answer(hit):
    """The built page, or a 304 with no body for a reader who holds it."""
    headers = {"ETag": '"%s"' % hit[2], "Cache-Control": "no-cache"}
    if _tag_matches(hit[2]):
        return "", 304, headers
    return app.response_class(hit[1], mimetype="text/html", headers=headers)


def _index_page(board_name, page):
    db = get_db()
    total_roots = db.execute(
        "SELECT COUNT(*) c FROM messages WHERE parent_id IS NULL AND board = ?" + hidden(),
        (board_name,)).fetchone()["c"]
    pages = max(1, -(-total_roots // THREADS_PER_PAGE))
    offset = (page - 1) * THREADS_PER_PAGE
    root_ids = [r["id"] for r in db.execute(
        "SELECT id FROM messages WHERE parent_id IS NULL AND board = ?" + hidden() +
        " ORDER BY created_at DESC LIMIT ? OFFSET ?",
        (board_name, THREADS_PER_PAGE, offset))]
    threads, rows = [], []
    if root_ids:
        marks = ",".join("?" * len(root_ids))
        rows = db.execute(
            f"SELECT id, thread_id, parent_id, subject, author_name, alias, created_at, hof_at, pinned,"
            f" chat_only FROM messages WHERE thread_id IN ({marks})", root_ids).fetchall()
        by_thread = {}
        for root in build_tree(rows):
            by_thread[root["id"]] = root
        threads = [by_thread[rid] for rid in root_ids if rid in by_thread]
        # the intro megathread is one line on the front page, not a tree of
        # every introduction and welcome: its root, and how many are inside
        intro = get_setting("chat_intro_id") or ""
        if intro.isdigit() and int(intro) in by_thread:
            t = by_thread[int(intro)]
            t["folded"] = sum(1 for r in rows if r["thread_id"] == t["id"] and r["id"] != t["id"])
            t["children"] = []
        poll_ids = {r["message_id"] for r in db.execute(
            f"SELECT message_id FROM polls WHERE message_id IN ({marks})", root_ids)}
        game_ids = {r["message_id"] for r in db.execute(
            f"SELECT message_id FROM games WHERE message_id IN ({marks})", root_ids)}
        for t in threads:
            t["has_poll"] = t["id"] in poll_ids
            t["has_game"] = t["id"] in game_ids
    gameday = pickem = None
    if board_name == "main":
        gameday = gameday_banner()
        try:
            # game day uses the live feed; Monday-Friday the week feed
            # finds Saturday's game early so picks get real runway
            gm = michigan_game_today() if gameday else michigan_game_this_week()
            if gm:
                mid = seed_gameday_pickem(db, gm)
                if mid:
                    harvest_pickem(db, gm, mid)
                    pickem = pickem_ticker(db, gm, mid)
        except Exception:
            pass   # the banner must never die over pick 'em bookkeeping
        try:
            seed_bowl_standings(db)
        except Exception:
            pass   # nor over the bowl standings
    return render_template("index.html", threads=threads, page=page, pages=pages,
                           board_name=board_name,
                           gameday=gameday, pickem=pickem,
                           pod=pod_box() if board_name == "main" else None,
                           read_ids=user_read_ids(db, current_user(),
                                                  (r["id"] for r in rows)))


@app.route("/message/<int:message_id>")
def message(message_id):
    db = get_db()
    msg = db.execute("SELECT * FROM messages WHERE id = ?", (message_id,)).fetchone()
    if msg is None or (msg["chat_only"] and not sees_chat_only()):
        abort(404)
    thread_rows = db.execute(
        "SELECT id, thread_id, parent_id, subject, author_name, alias, created_at, hof_at, pinned,"
        " chat_only FROM messages WHERE thread_id = ?", (msg["thread_id"],)).fetchall()
    roots = build_tree(thread_rows)
    thread = roots[0] if roots else None
    # a member may delete their own post only while it has no replies
    has_replies = any(r["parent_id"] == message_id for r in thread_rows)
    reply_subject = msg["subject"]
    if not reply_subject.lower().startswith("re"):
        reply_subject = "Re: " + reply_subject

    poll = db.execute("SELECT * FROM polls WHERE message_id = ?",
                      (message_id,)).fetchone()
    poll_options, my_vote, my_picks, total_votes, top_votes = [], None, set(), 0, 0
    if poll:
        options = db.execute("SELECT id, text FROM poll_options WHERE poll_id = ?"
                             " ORDER BY id", (poll["id"],)).fetchall()
        u = current_user()
        if poll["tally"] == "thread":
            by_opt, voters = poll_tally(db, poll, options, msg["thread_id"])
            poll_options = [{"id": o["id"], "text": o["text"],
                             "votes": len(by_opt[o["id"]]), "names": by_opt[o["id"]]}
                            for o in options]
            total_votes = len(voters)            # members, not ticks: multi counts once
            if u and u["id"] in voters:
                my_picks = set(voters[u["id"]][1])
        else:
            # the old ballot box, kept exactly as it was for the polls that
            # were voted on anonymously
            poll_options = db.execute(
                "SELECT o.id, o.text, COUNT(v.id) votes FROM poll_options o"
                " LEFT JOIN poll_votes v ON v.option_id = o.id"
                " WHERE o.poll_id = ? GROUP BY o.id, o.text ORDER BY o.id",
                (poll["id"],)).fetchall()
            total_votes = sum(r["votes"] for r in poll_options)
            if u:
                row = db.execute(
                    "SELECT option_id FROM poll_votes WHERE poll_id = ? AND user_id = ?",
                    (poll["id"], u["id"])).fetchone()
                my_vote = row["option_id"] if row else None
        top_votes = max((r["votes"] for r in poll_options), default=0)
    game = db.execute("SELECT * FROM games WHERE message_id = ?",
                      (message_id,)).fetchone()
    game_picks, my_pick, game_winners = [], None, []
    if game:
        game_picks = db.execute(
            "SELECT p.*, u.handle h FROM game_picks p JOIN users u ON u.id = p.user_id"
            " WHERE p.game_id = ? ORDER BY p.created_at", (game["id"],)).fetchall()
        u = current_user()
        if u:
            my_pick = next((p for p in game_picks if p["user_id"] == u["id"]), None)
        if game["final_a"] is not None and game_picks:
            def miss(p):
                return (abs(p["pick_a"] - game["final_a"])
                        + abs(p["pick_b"] - game["final_b"]))
            best = min(miss(p) for p in game_picks)
            game_winners = [p["h"] for p in game_picks if miss(p) == best]
    game_consensus = pick_consensus(game_picks)
    hof_votes = db.execute("SELECT COUNT(*) c FROM hof_votes WHERE message_id = ?",
                           (message_id,)).fetchone()["c"]
    u = current_user()
    my_hof_vote = bool(u and db.execute(
        "SELECT 1 FROM hof_votes WHERE message_id = ? AND user_id = ?",
        (message_id, u["id"])).fetchone())
    if u:
        # cross-device read sync: this link shows as read on their other devices
        db.execute("INSERT OR IGNORE INTO message_reads (user_id, message_id)"
                   " VALUES (?, ?)", (u["id"], message_id))
        db.commit()
    return render_template("message.html", msg=msg, thread=thread,
                           read_ids=user_read_ids(db, u, (r["id"] for r in thread_rows)),
                           hof_votes=hof_votes, my_hof_vote=my_hof_vote,
                           hof_threshold=int(get_setting("hof_threshold") or 5),
                           reply_subject=reply_subject, poll=poll,
                           poll_options=poll_options, my_vote=my_vote,
                           my_picks=my_picks,
                           total_votes=total_votes, top_votes=top_votes,
                           game=game,
                           game_picks=game_picks, my_pick=my_pick,
                           game_winners=game_winners,
                           game_consensus=game_consensus,
                           has_replies=has_replies)


def upload_to_streamable(path):
    """Forward a clip to Streamable; returns its page URL.

    The multipart body is assembled in a spooled temp file and streamed,
    never held in RAM — requests' files= builds the whole body in memory,
    which is how a big Sunday highlight clip OOMed the 512MB instance."""
    import requests
    import shutil
    import tempfile
    import uuid
    boundary = uuid.uuid4().hex
    with tempfile.TemporaryFile() as body:
        body.write(
            f"--{boundary}\r\nContent-Disposition: form-data; "
            f'name="file"; filename="{path.name}"\r\n'
            "Content-Type: application/octet-stream\r\n\r\n".encode())
        with open(path, "rb") as fh:
            shutil.copyfileobj(fh, body, 256 * 1024)
        body.write(f"\r\n--{boundary}--\r\n".encode())
        body.seek(0)
        resp = requests.post(
            "https://api.streamable.com/upload",
            auth=(STREAMABLE_EMAIL, STREAMABLE_PASSWORD),
            data=body,
            headers={"Content-Type":
                     f"multipart/form-data; boundary={boundary}"},
            timeout=180)
    resp.raise_for_status()
    code = resp.json().get("shortcode")
    if not code:
        raise ValueError("no shortcode in Streamable response")
    return f"https://streamable.com/{code}"


def save_uploaded_image():
    """First upload only (or None) — the edit page replaces the attachment."""
    files = [f for f in request.files.getlist("image_file") if f and f.filename]
    return _save_one_upload(files[0]) if files else None


def save_uploaded_images(limit=6):
    """All uploads in order, as serving URLs. One video max per post — extra
    clips are skipped so a single request can't sit on the video service."""
    files = [f for f in request.files.getlist("image_file") if f and f.filename]
    if len(files) > limit:
        flash(f"{limit} pictures max per post — kept the first {limit}.")
        files = files[:limit]
    urls, video_done = [], False
    for f in files:
        if Path(f.filename).suffix.lower() in ALLOWED_VIDEO_EXT:
            if video_done:
                flash("One video clip per post — extra clips were skipped.")
                continue
            video_done = True
        u = _save_one_upload(f)
        if u:
            urls.append(u)
    return urls


def _save_one_upload(f):
    """Store one uploaded picture/clip on the data disk; return its URL.

    Non-GIF images are downscaled to 1600px max and recompressed, which
    turns multi-MB phone photos into a few hundred KB. GIFs pass through
    untouched to preserve animation.
    """
    ext = Path(f.filename).suffix.lower()
    if ext in ALLOWED_AUDIO_EXT:
        # voice memos are an admin thing, by request: the person who wanted
        # them is the only one who posts them, and audio cannot be skimmed
        # the way a bad post can
        u = current_user()
        if not (u and u["is_admin"]):
            flash("Voice memos are admin-only.")
            return None
        name = secrets.token_hex(8) + ext
        path = UPLOAD_DIR / name
        f.save(path)
        if path.stat().st_size > VOICE_CAP:
            path.unlink(missing_ok=True)
            flash("That memo is too big — keep it under two minutes.")
            return None
        return url_for("uploads", filename=name)
    if ext not in ALLOWED_IMAGE_EXT | ALLOWED_VIDEO_EXT:
        flash("Uploads must be a picture (jpg, png, gif, webp, heic) or a short "
              "video clip (mp4, mov, webm).")
        return None
    name = secrets.token_hex(8) + ext
    path = UPLOAD_DIR / name
    f.save(path)
    if ext in ALLOWED_VIDEO_EXT:
        if STREAMABLE_EMAIL and STREAMABLE_PASSWORD:
            try:
                url = upload_to_streamable(path)
                path.unlink(missing_ok=True)
                return url
            except Exception:
                if path.stat().st_size <= LOCAL_VIDEO_CAP:
                    flash("The video service hiccuped — hosted this clip on "
                          "the board instead.")
                    return url_for("uploads", filename=name)
                path.unlink(missing_ok=True)
                flash("The video service isn't responding and this clip is too "
                      "big to host here — try again later, or put it on "
                      "YouTube and paste the link.")
                return None
        if path.stat().st_size > LOCAL_VIDEO_CAP:
            path.unlink(missing_ok=True)
            flash("Clips over 16MB need the video service, which isn't set up "
                  "— put it on YouTube and paste the link.")
            return None
        return url_for("uploads", filename=name)
    if ext != ".gif":
        try:
            from PIL import Image, ImageOps
            # at most two decodes at once: a 48MP photo is ~150MB decoded,
            # and unbounded concurrency OOMed the 512MB instance
            with IMG_WORK:
                img = Image.open(path)
                # JPEG: decode at reduced DCT scale — a fraction of the memory
                img.draft("RGB", (3200, 3200))
                img.thumbnail((1600, 1600))
                # EXIF rotation AFTER shrinking: transposing 1600px, not 8000px
                img = ImageOps.exif_transpose(img)
                if img.mode in ("RGBA", "LA", "P") and ext not in (".heic", ".heif"):
                    img.save(path)  # keep transparency in original format
                else:
                    jpg_path = path.with_suffix(".jpg")
                    img.convert("RGB").save(jpg_path, "JPEG", quality=85)
                    if jpg_path != path:
                        path.unlink()
                        path, name = jpg_path, jpg_path.name
        except Exception:
            if ext in (".heic", ".heif"):
                # a HEIC that didn't convert is a file nobody can see
                path.unlink(missing_ok=True)
                flash("That photo couldn't be read. Try saving it as a JPEG first.")
                return None
            pass  # unreadable as an image? keep the file as uploaded
    return url_for("uploads", filename=name)


@app.route("/uploads/<path:filename>")
def uploads(filename):
    return send_from_directory(UPLOAD_DIR, filename)


@app.errorhandler(413)
def too_large(_e):
    flash("That file is too big — 100MB max. For anything bigger, put it on "
          "YouTube and paste the link.")
    return redirect(request.referrer or url_for("index", board_name="main"))


# iOS and some browsers request these fixed root paths directly
@app.route("/favicon.ico")
def favicon_ico():
    return send_from_directory(APP_DIR / "static", "favicon.ico")


@app.route("/apple-touch-icon.png")
@app.route("/apple-touch-icon-precomposed.png")
def apple_touch_icon():
    return send_from_directory(APP_DIR / "static", "apple-touch-icon.png")


# subject-only conventions: a trailing *, or nm / (nm) / n/m / no message
SUBJECT_ONLY_RE = re.compile(r"(\*|\bnm\b|\(nm\)|\bn/m\b|no message)\s*$", re.I)
# a message box holding nothing but the marker
MARKER_ONLY_RE = re.compile(r"^[\s().\-]*(\*+|nm|n/m|no message)[\s().\-*]*$", re.I)


def subject_only(subject, body):
    """'nm' typed into the message box means what it means at the end of a
    subject: there is no message. Keep it out of the body and put the mark
    on the subject, so the post reads the way the board has read them for
    thirty years."""
    if body and MARKER_ONLY_RE.match(body):
        body = ""
        if not SUBJECT_ONLY_RE.search(subject):
            subject = subject + "*"
    return subject, body


@app.route("/post", methods=["GET", "POST"])
@app.route("/post/<int:reply_to>", methods=["GET", "POST"])
@login_required
def post(reply_to=None):
    db = get_db()
    parent = None
    if reply_to is not None:
        parent = db.execute("SELECT * FROM messages WHERE id = ?", (reply_to,)).fetchone()
        if parent is None or (parent["chat_only"] and not sees_chat_only()):
            abort(404)
    board = request.form.get("board") or request.args.get("board") or "main"
    if board not in BOARDS:
        board = "main"
    if parent is not None:
        board = parent["board"]
    if request.method == "POST":
        subject = request.form.get("subject", "").strip()
        body = resolve_gif_pages(resolve_reddit_links(request.form.get("body", "").strip()))
        subject, body = subject_only(subject, body)
        image_url = request.form.get("image_url", "").strip()
        poll_lines = [ln.strip() for ln in
                      request.form.get("poll_options", "").splitlines() if ln.strip()][:10]
        alias, alias_err = clean_alias(request.form.get("alias", ""),
                                       current_user(), db)
        if not subject:
            flash("A subject is required.")
        elif parent is None and len(poll_lines) == 1:
            flash("A poll needs at least two options (one per line).")
        elif alias_err:
            flash(alias_err)
        else:
            if image_url and not image_url.lower().startswith(("http://", "https://")):
                image_url = ""
            uploaded = save_uploaded_images()
            if uploaded:
                image_url = uploaded[0]
                if len(uploaded) > 1:
                    # extra pictures go inline in the body, absolute so the
                    # renderer embeds them
                    root = request.url_root.rstrip("/")
                    extras = "\n".join(
                        u if u.startswith("http") else root + u
                        for u in uploaded[1:])
                    body = (body + "\n\n" + extras).strip()
            user = current_user()
            now = now_utc_iso()
            # double-post guard: identical post by the same user in the last
            # two minutes (double-clicked button, back-button resubmit) just
            # lands on the existing message instead of inserting again
            cutoff = (datetime.now(timezone.utc) - timedelta(minutes=2)) \
                .replace(tzinfo=None).isoformat(timespec="seconds")
            dupe = db.execute(
                "SELECT id FROM messages WHERE user_id = ? AND subject = ?"
                " AND COALESCE(body, '') = COALESCE(?, '')"
                " AND COALESCE(parent_id, 0) = COALESCE(?, 0)"
                " AND created_at >= ?",
                (user["id"], subject, body or None,
                 parent["id"] if parent else None, cutoff)).fetchone()
            if dupe:
                flash("⚠️ No double posting, moron! ⚠️", "success")
                return redirect(url_for("message", message_id=dupe["id"]))
            image_size = request.form.get("image_size")
            if image_size not in ("small", "medium", "large"):
                image_size = None   # full size, the default
            # an admin's post can be pinned, kept to the chat-eligible, and
            # sent to the other board as it goes up, not only after
            admin = bool(user["is_admin"])
            pin = admin and bool(request.form.get("pin"))
            chat_only = (parent["chat_only"] if parent
                         else int(admin and bool(request.form.get("chat_only"))))
            send_over = admin and bool(request.form.get("crosspost")) and crosspost.enabled()
            cur = db.execute(
                "INSERT INTO messages (thread_id, parent_id, subject, body,"
                " image_url, author_name, user_id, created_at, ip_address,"
                " board, image_size, alias, chat_only, pinned)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (parent["thread_id"] if parent else None,
                 parent["id"] if parent else None,
                 subject, body or None, image_url or None,
                 user["handle"], user["id"], now, client_ip(), board,
                 image_size, alias, chat_only, 1 if pin else 0))
            new_id = cur.lastrowid
            flash("Posted! Go Blue!", "goblue")
            if parent is None:
                db.execute("UPDATE messages SET thread_id = ? WHERE id = ?",
                           (new_id, new_id))
                if len(poll_lines) >= 2:
                    # a poll is a thread with a scoreboard, names and all —
                    # unless the asker wants a secret ballot, which is the
                    # old anonymous box
                    pcur = db.execute(
                        "INSERT INTO polls (message_id, created_at, multi, tally)"
                        " VALUES (?, ?, ?, ?)",
                        (new_id, now, 1 if request.form.get("poll_multi") else 0,
                         "ballot" if request.form.get("poll_secret") else "thread"))
                    for line in poll_lines:
                        db.execute(
                            "INSERT INTO poll_options (poll_id, text) VALUES (?, ?)",
                            (pcur.lastrowid, line[:200]))
                team_a = request.form.get("team_a", "").strip()[:60]
                team_b = request.form.get("team_b", "").strip()[:60]
                if board == "scores" and team_a and team_b:
                    db.execute(
                        "INSERT INTO games (message_id, team_a, team_b, created_at)"
                        " VALUES (?, ?, ?, ?)", (new_id, team_a, team_b, now))
            db.commit()
            if send_over:
                msg = db.execute("SELECT * FROM messages WHERE id = ?", (new_id,)).fetchone()
                source = SITE_URL.rstrip("/") + url_for("message", message_id=new_id)
                try:
                    where = crosspost.send(msg, source)
                except Exception as e:
                    flash("Didn't go to %s: %s" % (crosspost.NAME, e))
                else:
                    db.execute("UPDATE messages SET crosspost_url = ? WHERE id = ?", (where, new_id))
                    db.commit()
                    flash("On %s." % crosspost.NAME, "success")
            return redirect(url_for("message", message_id=new_id))
    subject_prefill = ""
    if parent is not None:
        subject_prefill = parent["subject"]
        if not subject_prefill.lower().startswith("re:"):
            subject_prefill = "Re: " + subject_prefill
    return render_template("post.html", parent=parent, subject_prefill=subject_prefill,
                           board=board)


# ------------------------------------------------------------------- polls
#
# The old board's poll was a thread: the question in the subject, every
# answer a reply with a name on it. The widget here is a scoreboard over
# that thread, and a fast way to post the standard reply — it is not the
# ballot box. A member's newest bare-subject reply that names an option is
# their vote; a "Re:" subject is conversation and never counts.

def _poll_norm(text):
    s = (text or "").strip().lower()
    s = re.sub(r"\s*(\(nm\)|\bnm|\bn/m|\*+)\s*$", "", s)
    s = re.sub(r"[\s.!?\-–—:;,]+$", "", s)
    return re.sub(r"\s+", " ", s)


def poll_matches(subject, options, multi):
    """Which option ids a reply's subject votes for; [] if it isn't a vote."""
    raw = (subject or "").strip()
    if not raw or re.match(r"re\s*:", raw, re.IGNORECASE):
        return []
    s = _poll_norm(raw)
    if not s:
        return []
    ranked = sorted(options, key=lambda o: -len(o["text"]))   # longest first
    hits = []
    for o in ranked:
        n = _poll_norm(o["text"])
        if not n:
            continue
        if multi:
            # named anywhere as a whole word: "maize and blue*" is two votes
            pat = r"(?<![a-z0-9])" + re.escape(n) + r"(?![a-z0-9])"
            if re.search(pat, s):
                hits.append(o["id"])
                s = re.sub(pat, " ", s, count=1)
        elif s == n or (s.startswith(n) and not s[len(n)].isalnum()):
            return [o["id"]]          # "yes, obviously" is a yes
    return hits


def poll_tally(db, poll, options, thread_id):
    """-> ({option_id: [handles]}, {user_id: (handle, [option_ids])}).

    Two ways to vote, one tally. The buttons record a named pick without
    posting anything (the board asked: names in the box, no reply posts).
    A reply with a bare option as its subject counts too, the old way.
    For each member, whichever is newer wins."""
    latest = {}          # user_id -> (created_at, handle, [option_ids])
    for r in db.execute(
            "SELECT id, user_id, author_name, subject, created_at FROM messages"
            " WHERE thread_id = ? AND id != ? AND user_id IS NOT NULL"
            " ORDER BY created_at, id", (thread_id, thread_id)):
        hits = poll_matches(r["subject"], options, poll["multi"])
        if hits:
            latest[r["user_id"]] = (r["created_at"], r["author_name"], hits)
    picks = {}
    for r in db.execute(
            "SELECT p.user_id, p.option_id, p.created_at, u.handle FROM poll_picks p"
            " JOIN users u ON u.id = p.user_id WHERE p.poll_id = ?"
            " ORDER BY p.created_at", (poll["id"],)):
        when, handle, ids = picks.get(r["user_id"], (r["created_at"], r["handle"], []))
        picks[r["user_id"]] = (when, handle, ids + [r["option_id"]])
    for uid, pick in picks.items():
        if uid not in latest or pick[0] >= latest[uid][0]:
            latest[uid] = pick
    voters = {uid: (h, ids) for uid, (when, h, ids)
              in sorted(latest.items(), key=lambda kv: kv[1][0])}
    by_opt = {o["id"]: [] for o in options}
    for handle, hits in voters.values():
        for oid in hits:
            if oid in by_opt:
                by_opt[oid].append(handle)
    return by_opt, voters


@app.route("/poll/<int:poll_id>/vote", methods=["POST"])
@login_required
def poll_vote(poll_id):
    db = get_db()
    poll = db.execute("SELECT * FROM polls WHERE id = ?", (poll_id,)).fetchone()
    if poll is None:
        abort(404)
    if poll["tally"] == "thread":
        return _poll_pick(db, poll)
    option_id = request.form.get("option_id", type=int)
    valid = db.execute("SELECT 1 FROM poll_options WHERE id = ? AND poll_id = ?",
                       (option_id, poll_id)).fetchone()
    if valid is None:
        flash("Pick an option to vote.")
    else:
        db.execute(
            "INSERT INTO poll_votes (poll_id, option_id, user_id, created_at)"
            " VALUES (?, ?, ?, ?)"
            " ON CONFLICT(poll_id, user_id) DO UPDATE SET option_id = excluded.option_id",
            (poll_id, option_id, current_user()["id"],
             now_utc_iso()))
        db.commit()
    return redirect(url_for("message", message_id=poll["message_id"]))


def _poll_pick(db, poll):
    """The buttons: a named vote in the box, no post in the thread. Replaces
    whatever the member picked before."""
    user = current_user()
    ids = request.form.getlist("option_id", type=int)
    options = db.execute("SELECT id FROM poll_options WHERE poll_id = ?",
                         (poll["id"],)).fetchall()
    chosen = [o["id"] for o in options if o["id"] in ids]
    if not poll["multi"]:
        chosen = chosen[:1]
    if not chosen:
        flash("Pick an option to vote.")
        return redirect(url_for("message", message_id=poll["message_id"]))
    now = now_utc_iso()
    db.execute("DELETE FROM poll_picks WHERE poll_id = ? AND user_id = ?",
               (poll["id"], user["id"]))
    db.executemany(
        "INSERT INTO poll_picks (poll_id, user_id, option_id, created_at)"
        " VALUES (?, ?, ?, ?)", [(poll["id"], user["id"], oid, now) for oid in chosen])
    db.commit()
    return redirect(url_for("message", message_id=poll["message_id"]))
    root = db.execute("SELECT * FROM messages WHERE id = ?",
                      (poll["message_id"],)).fetchone()
    subject = ", ".join(o["text"] for o in chosen) + "*"
    # the same two-minute guard every post gets: a double tap is one vote
    cutoff = (datetime.now(timezone.utc) - timedelta(minutes=2)) \
        .replace(tzinfo=None).isoformat(timespec="seconds")
    dupe = db.execute(
        "SELECT id FROM messages WHERE user_id = ? AND parent_id = ?"
        " AND subject = ? AND created_at >= ?",
        (user["id"], root["id"], subject, cutoff)).fetchone()
    if dupe is None:
        db.execute(
            "INSERT INTO messages (thread_id, parent_id, subject, body, author_name,"
            " user_id, created_at, ip_address, board)"
            " VALUES (?, ?, ?, NULL, ?, ?, ?, ?, ?)",
            (root["thread_id"], root["id"], subject, user["handle"], user["id"],
             now_utc_iso(), client_ip(), root["board"]))
        db.commit()
        flash("Posted! Go Blue!", "goblue")
    return redirect(url_for("message", message_id=poll["message_id"]))


@app.route("/game/<int:game_id>/pick", methods=["POST"])
@login_required
def game_pick(game_id):
    db = get_db()
    game = db.execute("SELECT * FROM games WHERE id = ?", (game_id,)).fetchone()
    if game is None:
        abort(404)
    if game["final_a"] is not None:
        flash("Picks are locked — the final score is in.")
        return redirect(url_for("message", message_id=game["message_id"]))
    if game["kickoff_at"] and now_utc_iso() >= game["kickoff_at"]:
        flash("Picks locked at kickoff — see you next week.")
        return redirect(url_for("message", message_id=game["message_id"]))
    pick_a = request.form.get("pick_a", type=int)
    pick_b = request.form.get("pick_b", type=int)
    if pick_a is None or pick_b is None or not (0 <= pick_a <= 999 and 0 <= pick_b <= 999):
        flash("Enter a score for both teams.")
    else:
        db.execute(
            "INSERT INTO game_picks (game_id, user_id, pick_a, pick_b, created_at)"
            " VALUES (?, ?, ?, ?, ?)"
            " ON CONFLICT(game_id, user_id) DO UPDATE SET"
            " pick_a = excluded.pick_a, pick_b = excluded.pick_b,"
            " created_at = excluded.created_at",
            (game_id, current_user()["id"], pick_a, pick_b, now_utc_iso()))
        db.commit()
    return redirect(url_for("message", message_id=game["message_id"]))


@app.route("/game/<int:game_id>/final", methods=["POST"])
@login_required
def game_final(game_id):
    db = get_db()
    game = db.execute("SELECT * FROM games WHERE id = ?", (game_id,)).fetchone()
    if game is None:
        abort(404)
    msg = db.execute("SELECT * FROM messages WHERE id = ?",
                     (game["message_id"],)).fetchone()
    user = current_user()
    if msg["user_id"] != user["id"] and not user["is_admin"]:
        abort(403)
    final_a = request.form.get("final_a", type=int)
    final_b = request.form.get("final_b", type=int)
    if final_a is None or final_b is None or not (0 <= final_a <= 999 and 0 <= final_b <= 999):
        flash("Enter the final score for both teams.")
    else:
        db.execute("UPDATE games SET final_a = ?, final_b = ? WHERE id = ?",
                   (final_a, final_b, game_id))
        db.commit()
    return redirect(url_for("message", message_id=game["message_id"]))


@app.route("/scores/leaderboard")
def leaderboard():
    db = get_db()
    finished = db.execute(
        "SELECT * FROM games WHERE final_a IS NOT NULL").fetchall()
    wins, played = {}, {}
    for gm in finished:
        picks = db.execute(
            "SELECT p.*, u.handle h FROM game_picks p JOIN users u ON u.id = p.user_id"
            " WHERE p.game_id = ?", (gm["id"],)).fetchall()
        if not picks:
            continue
        def miss(p):
            return abs(p["pick_a"] - gm["final_a"]) + abs(p["pick_b"] - gm["final_b"])
        best = min(miss(p) for p in picks)
        for p in picks:
            played[p["h"]] = played.get(p["h"], 0) + 1
            if miss(p) == best:
                wins[p["h"]] = wins.get(p["h"], 0) + 1
    rows = sorted(
        ({"handle": h, "wins": wins.get(h, 0), "played": c}
         for h, c in played.items()),
        key=lambda r: (-r["wins"], r["handle"].lower()))
    return render_template("leaderboard.html", rows=rows,
                           total_games=len(finished))


# ------------------------------------------------------- live scoreboard

SCOREBOARD_URLS = {
    # groups=80 = all of FBS. Without it ESPN serves a curated top-25-ish
    # slate, and a week Michigan isn't on it would silently skip GAME DAY.
    # (Audit credit: Andy.) CBB stays curated — a full D-I hoops Saturday
    # is 150+ games of noise.
    "CFB": "https://site.api.espn.com/apis/site/v2/sports/football/"
           "college-football/scoreboard?groups=80&limit=250",
    "CBB": "https://site.api.espn.com/apis/site/v2/sports/basketball/mens-college-basketball/scoreboard",
}
SCORE_CACHE = {"at": -999.0, "games": []}
SCORE_LOCK = threading.Lock()
STATE_ORDER = {"in": 0, "pre": 1, "post": 2}


def _parse_event(sport, ev):
    """One ESPN scoreboard event -> our game dict."""
    comp = ev["competitions"][0]
    home = next(c for c in comp["competitors"]
                if c.get("homeAway") == "home")
    away = next(c for c in comp["competitors"]
                if c.get("homeAway") == "away")
    st = ev.get("status", {}).get("type", {})
    # who's carrying it, when ESPN says: "BTN", "FOX", "CBS"...
    network = ""
    for b in comp.get("broadcasts") or []:
        names = b.get("names") or []
        if names:
            network = names[0]
            break
    if not network:
        for b in comp.get("geoBroadcasts") or []:
            network = (b.get("media") or {}).get("shortName") or ""
            if network:
                break
    return {
        "sport": sport,
        "network": network,
        # early in the week ESPN lists a game with a placeholder time and
        # timeValid false; that is "TBA", not a kickoff
        "time_valid": ev.get("timeValid", True) is not False,
        "away": away["team"].get("abbreviation", "?"),
        "home": home["team"].get("abbreviation", "?"),
        "away_name": away["team"].get("shortDisplayName")
            or away["team"].get("displayName", "?"),
        "home_name": home["team"].get("shortDisplayName")
            or home["team"].get("displayName", "?"),
        "away_score": away.get("score", ""),
        "home_score": home.get("score", ""),
        "status": st.get("shortDetail", ""),
        "state": st.get("state", "pre"),
        "date": ev.get("date", ""),
    }


def _fresh_for_scoreboard(date_str, state):
    """True for games that belong on TODAY'S scoreboard: dated today
    (board time), or in progress and started within the last 12 hours
    (a real game can cross midnight; a game ESPN forgot to flip to
    Final should not haunt the board until Monday). On an idle day
    ESPN returns the nearest scheduled slate — November hoops in
    August, last Saturday's stragglers — and those shouldn't show."""
    try:
        start = datetime.fromisoformat(date_str.replace("Z", "+00:00"))
    except (AttributeError, ValueError):
        return True   # unparseable date: let it through rather than hide
    if start.astimezone(BOARD_TZ).date() == \
            datetime.now(timezone.utc).astimezone(BOARD_TZ).date():
        return True
    return (state == "in"
            and timedelta() <= datetime.now(timezone.utc) - start
            <= timedelta(hours=12))


def _on_todays_slate(gm):
    return _fresh_for_scoreboard(gm["date"], gm["state"])


def fetch_scoreboards():
    """Today's CFB/CBB slates from ESPN's public scoreboard feed."""
    import requests
    games = []
    for sport, url in SCOREBOARD_URLS.items():
        try:
            data = requests.get(url, timeout=6).json()
            for ev in data.get("events", []):
                gm = _parse_event(sport, ev)
                if _on_todays_slate(gm):
                    games.append(gm)
        except Exception:
            continue  # one sport failing shouldn't blank the other
    games.sort(key=lambda gm: STATE_ORDER.get(gm["state"], 3))
    return games


# The Slippery Rock score has been announced at Michigan Stadium since the
# 1950s. The board carries it too, on Saturdays, with no explanation — same
# as the stadium. Division II is group 57 in ESPN's scoreboard feed.
SRU_URL = ("https://site.api.espn.com/apis/site/v2/sports/football/"
           "college-football/scoreboard?groups=57&limit=200")
SRU_CACHE = {"at": -1e9, "game": None}
SRU_LOCK = threading.Lock()


def fetch_slippery_rock():
    """Slippery Rock's game today, or None."""
    import requests
    try:
        data = requests.get(SRU_URL, timeout=6).json()
    except Exception:
        return None
    for ev in data.get("events", []):
        try:
            teams = ev["competitions"][0]["competitors"]
            rock = next((c for c in teams
                         if "slippery rock" in c["team"].get("displayName", "").lower()),
                        None)
            if rock is None:
                continue
            st = ev.get("status", {}).get("type", {})
            if not _fresh_for_scoreboard(ev.get("date", ""),
                                         st.get("state", "pre")):
                continue   # Thursday's final has no business on Monday
            other = next(c for c in teams if c is not rock)
            return {
                "opponent": (other["team"].get("abbreviation")
                             or other["team"].get("displayName", "?")),
                "at_home": rock.get("homeAway") == "home",
                "score": rock.get("score", ""),
                "opp_score": other.get("score", ""),
                "status": st.get("shortDetail", ""),
                "state": st.get("state", "pre"),
            }
        except Exception:
            continue
    return None


def slippery_rock_line():
    """One rendered line for the scoreboard on any day they play, or None."""
    gm = refresh_cache(SRU_CACHE, SRU_LOCK, "game", 300, fetch_slippery_rock)
    if not gm:
        return None
    versus = "vs" if gm["at_home"] else "at"
    if gm["state"] == "pre":
        return f"Slippery Rock {versus} {gm['opponent']} · {gm['status']}"
    return (f"Slippery Rock {gm['score']} — {gm['opponent']} {gm['opp_score']}"
            f" · {gm['status']}")


def refresh_cache(cache, lock, key, ttl, fetch, keep_empty=False):
    """Serve cache[key]. When it has gone stale, refresh it in a background
    thread and hand back the stale value now — a page never waits on ESPN or
    YouTube, and never queues behind another page that is.

    Before this, the request that found a cache stale did the fetch itself,
    under the lock, with every other request for the same thing waiting
    behind it: once a minute on game day for the scoreboard, once an hour
    for the week's game (eight ESPN calls, since their range query died),
    every five minutes for Slippery Rock. Members read that as "the site is
    slow, sometimes". Only the very first fill after a start waits, so a
    fresh deploy doesn't show an empty scoreboard. keep_empty: an empty
    fetch keeps the last good value, for ESPN's hiccups."""
    now = time.monotonic()
    with lock:
        if now - cache["at"] <= ttl or cache.get("_busy"):
            return cache[key]
        cache["_busy"] = True
        first = cache["at"] < 0

    def run():
        with app.app_context():
            try:
                fresh = fetch()
            except Exception:
                fresh = cache[key] if keep_empty else None
        with lock:
            if fresh or not keep_empty or not cache[key]:
                cache[key] = fresh
            cache["at"] = time.monotonic()
            cache["_busy"] = False

    if first:
        run()
    else:
        threading.Thread(target=run, daemon=True, name="refresh-" + key).start()
    return cache[key]


def live_games():
    """The cached scoreboard slate, refreshed at most once a minute."""
    return refresh_cache(SCORE_CACHE, SCORE_LOCK, "games", 60, fetch_scoreboards,
                         keep_empty=True)


def michigan_game_today():
    """Michigan's FOOTBALL game on today's slate (raw feed dict), or None.
    Football only, by decree: this feeds the GAME DAY banner and the
    Skeeps pick 'em, and those are Saturday traditions — a Tuesday hoops
    game stays on the scoreboard where it belongs."""
    today = datetime.now(timezone.utc).astimezone(BOARD_TZ).date()
    best = None
    for gm in live_games():
        if gm.get("sport") != "CFB":
            continue
        if "MICH" not in (gm["away"], gm["home"]):
            continue
        try:
            gd = datetime.fromisoformat(
                gm["date"].replace("Z", "+00:00")).astimezone(BOARD_TZ).date()
        except ValueError:
            continue
        if gd != today:
            continue
        if gm["state"] == "in":
            return gm
        if best is None or (gm["state"] == "pre" and best["state"] == "post"):
            best = gm   # an upcoming game outranks an earlier final
    return best


# Pick 'em opens Monday, not game morning, so the board needs to see the
# coming Saturday days ahead: same ESPN feed, queried for the current
# Mon-Sun week. One lookup an hour is plenty — schedules don't move.
WEEK_CACHE = {"at": -1e9, "game": None}
WEEK_LOCK = threading.Lock()


def fetch_week_michigan():
    """Michigan's upcoming CFB game in the current Mon-Sun board week,
    or None on an idle week (or once the game is behind us).

    Writes what it saw to WEEK_CACHE["why"], so a Monday with no thread
    can be explained from /admin/pickem-check instead of guessed at."""
    import requests
    today = datetime.now(timezone.utc).astimezone(BOARD_TZ).date()
    monday = today - timedelta(days=today.weekday())
    span = f"{monday:%Y%m%d}-{monday + timedelta(days=6):%Y%m%d}"
    why = {"span": span, "today": str(today), "events": 0, "michigan": [],
           "skipped": 0, "error": None, "result": None, "method": "range",
           "at": now_utc_iso()}
    found = None
    try:
        joiner = "&" if "?" in SCOREBOARD_URLS["CFB"] else "?"
        resp = requests.get(f"{SCOREBOARD_URLS['CFB']}{joiner}dates={span}",
                            timeout=6)
        data = resp.json()
        events = list(data.get("events", []))
        if not events:
            # keep enough of what ESPN actually said to tell "the range
            # form is dead" from "we're being told no": status, the
            # body's top-level keys, and a short piece of it
            why["range_reply"] = {
                "status": resp.status_code,
                "keys": sorted(data.keys())[:12] if isinstance(data, dict)
                        else type(data).__name__,
                "snippet": resp.text[:300],
            }
            # A whole week with nothing in it isn't a bye, it's the feed:
            # the range form of the query came back empty on 2026-09-21
            # with Iowa five days out. Ask for each day on its own — the
            # single-day form is what the live scoreboard uses every
            # Saturday, and it works.
            why["method"] = "per-day"
            why["days"] = {}
            for i in range(7):
                day = monday + timedelta(days=i)
                try:
                    got = requests.get(
                        f"{SCOREBOARD_URLS['CFB']}{joiner}dates={day:%Y%m%d}",
                        timeout=6).json().get("events", [])
                except Exception as e:
                    why["days"][str(day)] = f"{type(e).__name__}: {e}"
                    continue
                why["days"][str(day)] = len(got)
                events.extend(got)
        why["events"] = len(events)
        for ev in events:
            # one malformed event elsewhere on the slate — a TBD opponent,
            # a postponed game with half a competitor — must not cost us
            # Michigan's, so each is parsed on its own
            try:
                gm = _parse_event("CFB", ev)
            except Exception:
                why["skipped"] += 1
                continue
            if "MICH" not in (gm["away"], gm["home"]):
                continue
            seen = {"game": f"{gm['away']} at {gm['home']}",
                    "date": gm["date"], "state": gm["state"]}
            why["michigan"].append(seen)
            try:
                gd = datetime.fromisoformat(
                    gm["date"].replace("Z", "+00:00")).astimezone(BOARD_TZ).date()
            except ValueError:
                seen["skipped"] = "unreadable date"
                continue
            seen["board_date"] = str(gd)
            if found is None and gd >= today and gm["state"] != "post":
                found = gm
        if found:
            why["result"] = "found"
        elif why["michigan"]:
            why["result"] = "michigan's game this week is already over"
        elif not events:
            why["result"] = ("espn returned no games at all for the week —"
                             " a feed problem, not a bye")
        else:
            why["result"] = "no michigan game in this mon-sun span (idle week)"
    except Exception as e:
        why["error"] = f"{type(e).__name__}: {e}"
        why["result"] = "error"
    WEEK_CACHE["why"] = why
    return found


def michigan_game_this_week():
    return refresh_cache(WEEK_CACHE, WEEK_LOCK, "game", 3600, fetch_week_michigan)


def gameday_banner():
    """Michigan's game on today's slate, shaped for the homepage banner —
    None on the ~340 days a year there isn't one."""
    best = michigan_game_today()
    if best is None:
        return None
    home = best["home"] == "MICH"
    opp = best["away"] if home else best["home"]
    if best["state"] == "pre":
        line = f"Michigan {'vs' if home else 'at'} {opp} · {best['status']}"
    elif best["state"] == "in":
        mich = best["home_score"] if home else best["away_score"]
        theirs = best["away_score"] if home else best["home_score"]
        line = f"MICH {mich} — {opp} {theirs} · {best['status']}"
    else:
        mich = best["home_score"] if home else best["away_score"]
        theirs = best["away_score"] if home else best["home_score"]
        line = f"FINAL: MICH {mich} — {opp} {theirs}"
    # deliberately no chat link: game day belongs to the board itself
    return {"line": line, "state": best["state"]}


# ------------------------------------------------ game day pick 'em engine
#
# On a Michigan game day the board seeds the official Pick 'em thread on
# Scores itself (posting as the reserved account "Skeeps"), fills in the
# real final score when ESPN reports it, and feeds the homepage banner a
# ticker of who's picking well. No admin typing anywhere.

PICKEM_LOCK = threading.Lock()


def board_user_id(db):
    """Skeeps, the reserved scorekeeping account (named for the Ann Arbor
    bar; the pun is the job description). Unloginable: its password hash
    ('!') can never verify. The name is reserved at init_db."""
    row = db.execute("SELECT id, password_hash FROM users"
                     " WHERE handle = 'Skeeps'").fetchone()
    if row is None:
        cur = db.execute(
            "INSERT INTO users (handle, password_hash, created_at)"
            " VALUES ('Skeeps', '!', ?)", (now_utc_iso(),))
        db.commit()
        return cur.lastrowid
    if row["password_hash"] != "!":
        return None   # a human somehow owns the name; never post as them
    return row["id"]


def _pickem_key(gm):
    """Settings key for a game's thread — keyed by the GAME's local date,
    so the thread seeded on Monday is the same one found on Saturday."""
    try:
        day = datetime.fromisoformat(
            gm["date"].replace("Z", "+00:00")).astimezone(BOARD_TZ)
    except (KeyError, ValueError):
        day = datetime.now(timezone.utc).astimezone(BOARD_TZ)
    return f"pickem_msg_{day.strftime('%Y-%m-%d')}"


def _kickoff_naive_iso(gm):
    """The game's kickoff as stored-format (naive UTC) ISO, or None (also
    None while ESPN's time is a TBA placeholder: picks must not lock on it)."""
    if gm.get("time_valid") is False:
        return None
    try:
        return (datetime.fromisoformat(gm["date"].replace("Z", "+00:00"))
                .astimezone(timezone.utc).replace(tzinfo=None)
                .isoformat(timespec="seconds"))
    except (KeyError, ValueError):
        return None


def seed_gameday_pickem(db, gm):
    """Ensure today's official Pick 'em thread exists; enter the final once
    ESPN has it. Returns the thread's message id, or None."""
    with PICKEM_LOCK:
        mid = get_setting(_pickem_key(gm))
        home = gm["home"] == "MICH"
        opp = gm["away_name"] if home else gm["home_name"]
        if not mid:
            if gm["state"] == "post":
                return None   # never seed a pick 'em after the game ended
            uid = board_user_id(db)
            if uid is None:
                return None
            cur = db.execute(
                "INSERT INTO messages (thread_id, parent_id, subject, body,"
                " author_name, user_id, created_at, board, pinned)"
                " VALUES (NULL, NULL, ?, ?, 'Skeeps', ?, ?, 'scores', 1)",
                (f"🏈 Michigan {'vs' if home else 'at'} {opp}*",
                 "Official game-day Pick 'em — enter your final score below "
                 "before kickoff. Skeeps keeps score: the real final goes in "
                 "automatically and the winner gets crowned.",
                 uid, now_utc_iso()))
            mid = cur.lastrowid
            db.execute("UPDATE messages SET thread_id = ? WHERE id = ?",
                       (mid, mid))
            db.execute(
                "INSERT INTO games (message_id, team_a, team_b, created_at,"
                " kickoff_at, network) VALUES (?, 'Michigan', ?, ?, ?, ?)",
                (mid, opp, now_utc_iso(), _kickoff_naive_iso(gm),
                 gm.get("network") or None))
            db.commit()
            set_setting(_pickem_key(gm), str(mid))
        mid = int(mid)
        ko = _kickoff_naive_iso(gm)
        if ko:
            # backfill: a thread seeded before kickoff enforcement existed,
            # or while ESPN still had the time as TBA
            db.execute("UPDATE games SET kickoff_at = ? WHERE message_id = ?"
                       " AND kickoff_at IS NULL", (ko, mid))
        if gm.get("network"):
            db.execute("UPDATE games SET network = ? WHERE message_id = ?"
                       " AND (network IS NULL OR network = '')", (gm["network"], mid))
        if gm["state"] == "post":
            game = db.execute("SELECT * FROM games WHERE message_id = ?",
                              (mid,)).fetchone()
            if game and game["final_a"] is None:
                try:
                    mich = int(gm["home_score"] if home else gm["away_score"])
                    them = int(gm["away_score"] if home else gm["home_score"])
                except ValueError:
                    return mid
                db.execute("UPDATE games SET final_a = ?, final_b = ?"
                           " WHERE id = ?", (mich, them, game["id"]))
                # game's over: the thread comes down off the header pin
                db.execute("UPDATE messages SET pinned = 0 WHERE id = ?",
                           (mid,))
                db.commit()
    return mid


def pickem_ticker(db, gm, mid):
    """One line for the banner: open / if-it-ended-now / winner.
    Also carries the matchup and the game's weekday for the quieter
    Monday-to-Friday homepage line."""
    game = db.execute("SELECT * FROM games WHERE message_id = ?",
                      (mid,)).fetchone()
    if game is None:
        return None
    at_home = gm["home"] == "MICH"
    matchup = (f"Michigan {'vs' if at_home else 'at'} "
               f"{gm['away_name'] if at_home else gm['home_name']}")
    try:
        day = datetime.fromisoformat(
            gm["date"].replace("Z", "+00:00")).astimezone(BOARD_TZ).strftime("%A")
    except (KeyError, ValueError):
        day = ""
    # "Sat 12:00 PM EDT on BTN" once ESPN has set the time; the weekday until then
    when = kickoff_label(game["kickoff_at"], game["network"]) or day
    picks = db.execute(
        "SELECT p.pick_a, p.pick_b, u.handle h FROM game_picks p"
        " JOIN users u ON u.id = p.user_id WHERE p.game_id = ?",
        (game["id"],)).fetchall()
    if game["final_a"] is not None and picks:
        def miss(p):
            return (abs(p["pick_a"] - game["final_a"])
                    + abs(p["pick_b"] - game["final_b"]))
        best = min(miss(p) for p in picks)
        winners = [p["h"] for p in picks if miss(p) == best]
        return {"kind": "post", "mid": mid, "matchup": matchup, "day": day, "when": when,
                "text": f"🏆 Pick 'em: {', '.join(winners)} "
                        f"take{'s' if len(winners) == 1 else ''} the week "
                        f"(final {game['final_a']}–{game['final_b']})"}
    if gm["state"] == "in" and picks:
        home = gm["home"] == "MICH"
        try:
            mich = int(gm["home_score"] if home else gm["away_score"])
            them = int(gm["away_score"] if home else gm["home_score"])
        except ValueError:
            return None
        ranked = sorted(picks, key=lambda p: (abs(p["pick_a"] - mich)
                                              + abs(p["pick_b"] - them)))
        lead = " · ".join(f"{p['h']} ({p['pick_a']}–{p['pick_b']})"
                          for p in ranked[:3])
        text = f"🎯 If it ended now: {lead}"
        if len(ranked) >= 5:
            w = ranked[-1]
            text += f" — way off: {w['h']} ({w['pick_a']}–{w['pick_b']})"
        return {"kind": "in", "mid": mid, "matchup": matchup,
                "day": day, "when": when, "text": text}
    n = len(picks)
    return {"kind": "pre", "mid": mid, "matchup": matchup, "day": day, "when": when,
            "text": f"🎯 Pick 'em is open — {n} pick{'' if n == 1 else 's'} in"}


# The board predicted finals in bare threads ("M 48 WMU 10*") for thirty
# years before there was a form. Skeeps reads those too: a game-week root
# post on Scores whose subject parses as a score IS that member's pick.

PICK_NUM_RE = re.compile(r"\d{1,3}")
PICK_MICH_TOKENS = {"m", "um", "mich", "michigan", "wolverines"}


def parse_pick_subject(subject):
    """(michigan, opponent) read from an old-fashioned score subject, or
    None. Accepts 'M 48 WMU 10*', 'Michigan 22 Western Michigan 17',
    '35-10 UM', bare '42-17'. Rejects subjects with words but no Michigan
    token ('Tigers win 5-3') so ordinary threads never become picks."""
    s = (subject or "").strip().lower()
    nums = [(m.start(), int(m.group())) for m in PICK_NUM_RE.finditer(s)]
    if len(nums) != 2:
        return None
    (pos_a, a), (pos_b, b) = nums
    if not (0 <= a <= 150 and 0 <= b <= 150):
        return None
    words = re.findall(r"[a-z][a-z&']*", s)
    if words and not any(w in PICK_MICH_TOKENS for w in words):
        return None
    def word_before(pos):
        m = re.search(r"([a-z][a-z&']*)\s*[-=:.]?\s*$", s[:pos])
        return m.group(1) if m else None
    if (word_before(pos_b) in PICK_MICH_TOKENS
            and word_before(pos_a) not in PICK_MICH_TOKENS):
        return (b, a)   # 'WMU 10 Michigan 45' — Michigan named second
    return (a, b)       # the board says its own team first


def pick_consensus(picks):
    """The board's collective prediction: mean, median, and the most
    popular exact score. None under 3 picks — two guys agreeing is a
    coincidence, not a consensus. (Andy's curiosity.)"""
    if len(picks) < 3:
        return None
    from statistics import mean, median
    from collections import Counter
    a = [p["pick_a"] for p in picks]
    b = [p["pick_b"] for p in picks]
    def fmt(x):
        return f"{x:.1f}".rstrip("0").rstrip(".")
    (ma, mb), mc = Counter(zip(a, b)).most_common(1)[0]
    return {"n": len(picks),
            "mean": f"{fmt(mean(a))}–{fmt(mean(b))}",
            "median": f"{fmt(median(a))}–{fmt(median(b))}",
            "mode": f"{ma}–{mb} (×{mc})" if mc >= 2 else None}


def harvest_pickem(db, gm, mid):
    """Count the old-fashioned picks: root posts on Scores from the game
    week, before kickoff, whose subject parses as a score. INSERT OR
    IGNORE only — a pick made in the thread always outranks parsing, and
    nothing is ever overwritten."""
    game = db.execute("SELECT * FROM games WHERE message_id = ?",
                      (mid,)).fetchone()
    if game is None or game["final_a"] is not None:
        return
    try:
        kickoff = datetime.fromisoformat(gm["date"].replace("Z", "+00:00"))
    except (KeyError, ValueError):
        return
    kick_local = kickoff.astimezone(BOARD_TZ)
    monday = (kick_local - timedelta(days=kick_local.weekday())).replace(
        hour=0, minute=0, second=0, microsecond=0)
    monday_utc = monday.astimezone(timezone.utc).replace(tzinfo=None)
    kickoff_naive = kickoff.replace(tzinfo=None)
    rows = db.execute(
        "SELECT subject, user_id, created_at FROM messages"
        " WHERE board = 'scores' AND parent_id IS NULL"
        " AND user_id IS NOT NULL AND id != ? AND created_at >= ?",
        (mid, monday_utc.isoformat(timespec="seconds"))).fetchall()
    added = False
    for r in rows:
        try:
            when = datetime.fromisoformat(r["created_at"])
        except ValueError:
            continue
        if when >= kickoff_naive:
            continue   # posted after kickoff: a score update, not a pick
        pick = parse_pick_subject(r["subject"])
        if pick is None:
            continue
        cur = db.execute(
            "INSERT OR IGNORE INTO game_picks"
            " (game_id, user_id, pick_a, pick_b, created_at)"
            " VALUES (?, ?, ?, ?, ?)",
            (game["id"], r["user_id"], pick[0], pick[1], r["created_at"]))
        added = added or cur.rowcount > 0
    if added:
        db.commit()


# ---------------------------------------------------------------- pod day
#
# The Victors Pod (Nikos & gbmcq) publishes to YouTube every Wednesday.
# The channel's built-in RSS feed tells us the newest upload; the homepage
# shows a collapsed player while the episode is fresh — two days from
# upload, or the stream's own day — so a skipped week means no box at all.
# (It was "Wednesdays only" until an episode went up at 9:16 PM Wednesday
# and the box lived under three hours.)

POD_FEED = "https://www.youtube.com/feeds/videos.xml?channel_id={cid}"
POD_CACHE = {"at": -1e9, "video": None}
POD_LOCK = threading.Lock()


def pod_playable(video_id):
    """The RSS feed still lists videos YouTube has taken down (a
    copyright-struck stream, a deleted upload), and embedding one puts a
    dead player on the homepage. oEmbed answers 200 only for videos that
    actually play. On a network hiccup, benefit of the doubt."""
    import requests
    try:
        r = requests.get(
            "https://www.youtube.com/oembed",
            params={"url": f"https://www.youtube.com/watch?v={video_id}",
                    "format": "json"},
            timeout=4)
        return r.status_code == 200
    except Exception:
        return True


class PodFeedDown(Exception):
    """The channel's feed couldn't be fetched or read."""


def fetch_latest_pod():
    """Newest OUR-SHOW entry on the pod channel (uploads and
    scheduled streams alike):
    dict(video_id, title, published), or None when the feed has no entry
    for the show. The channel hosts several shows, so entries are filtered
    by title (podcast_title_filter setting); blank filter = whole channel.
    Raises PodFeedDown when the feed can't be read at all, which is not
    the same as there being nothing new."""
    import requests
    import xml.etree.ElementTree as ET
    cid = (get_setting("podcast_channel_id") or "").strip()
    if not cid:
        return None
    show = (get_setting("podcast_title_filter") or "").strip().lower()
    try:
        raw = requests.get(POD_FEED.format(cid=cid), timeout=8).text
        root = ET.fromstring(raw)
        ns = {"a": "http://www.w3.org/2005/Atom",
              "yt": "http://www.youtube.com/xml/schemas/2015"}
        best = None
        for entry in root.findall("a:entry", ns):
            vid = entry.findtext("yt:videoId", "", ns)
            pub = entry.findtext("a:published", "", ns)
            title = entry.findtext("a:title", "", ns)
            if not vid or not pub:
                continue
            if show and show not in title.lower():
                continue   # some other show on the channel
            when = datetime.fromisoformat(pub)
            if best is None or when > best["published"]:
                best = {"video_id": vid, "title": title, "published": when}
        # No playability gate here: a SCHEDULED stream fails the oEmbed
        # check the same way a removed video does, and the box should go
        # up Wednesday morning in anticipation of the show. The title
        # filter already keeps other shows' corpses out.
        return best
    except Exception as e:
        raise PodFeedDown(repr(e))


def pod_stream_window(video_id):
    """'upcoming' if the video is a scheduled stream, 'today' if it is live
    now or its broadcast started within the last 24 hours, 'unknown' if the
    watch page couldn't be read, else None. The RSS feed dates a scheduled
    stream by when the schedule was CREATED — days before showtime — so feed
    freshness alone can't see anticipation. The watch page can."""
    import requests
    try:
        html = requests.get(
            f"https://www.youtube.com/watch?v={video_id}", timeout=6,
            headers={"User-Agent": "Mozilla/5.0"}).text
    except Exception:
        return "unknown"
    return _stream_window_from(html)


def _stream_window_from(html):
    if '"isUpcoming":true' in html:
        return "upcoming"
    # live right now: YouTube says so in the page before any start time
    # settles, and that moment is exactly Wednesday evening
    if '"isLiveNow":true' in html or '"isLive":true' in html:
        return "today"
    m = re.search(r'"startTimestamp":"([^"]+)"', html)
    if m:
        try:
            started = datetime.fromisoformat(m.group(1))
            if started.tzinfo is None:
                started = started.replace(tzinfo=timezone.utc)
            if timedelta() <= datetime.now(timezone.utc) - started <= timedelta(hours=24):
                return "today"
        except ValueError:
            pass
    return None


POD_FRESH_HOURS = 48


def pod_box():
    """The homepage pod box, or None: the newest episode while it is fresh
    (two days from upload), or the scheduled/live stream, so the box goes
    up the morning of the show in anticipation."""
    def fetch():
        try:
            video = fetch_latest_pod()
        except PodFeedDown:
            return POD_CACHE["video"]   # YouTube didn't answer: leave the box as it is
        if video:
            age = datetime.now(timezone.utc) - video["published"]
            fresh = age <= timedelta(hours=POD_FRESH_HOURS)
            if not fresh:
                window = pod_stream_window(video["video_id"])
                # this week's stream: show it. A watch page we couldn't
                # read gets a day's grace past the fresh window and no
                # more: the week of Nov 16 the page was unreadable from the
                # server all week, and the box stayed up all week with it.
                if window is None or (window == "unknown" and age > timedelta(hours=POD_FRESH_HOURS + 24)):
                    video = None
        return video

    # 15-minute cache: the box should flip to the new episode soon after
    # it uploads, and come down on its own two days later. A refresh that
    # can't reach YouTube keeps the box as it is (it once took it down, on
    # 2026-11-11), but an episode that has aged out takes it down. It used
    # to be keep_empty, which could not tell the two apart: from Dec 17 the
    # box stayed up for a week and more, until the next restart.
    return refresh_cache(POD_CACHE, POD_LOCK, "video", 900, fetch)


@app.route("/scores/live.json")
def scores_live():
    return {"games": live_games(), "sru": slippery_rock_line()}


@app.route("/admin/pod-check")
@admin_required
def pod_check():
    """One-off: why is the pod box showing (or not) right now?"""
    import requests
    import xml.etree.ElementTree as ET
    cid = (get_setting("podcast_channel_id") or "").strip()
    show = (get_setting("podcast_title_filter") or "").strip()
    entries = []
    try:
        raw = requests.get(POD_FEED.format(cid=cid), timeout=8).text
        root = ET.fromstring(raw)
        ns = {"a": "http://www.w3.org/2005/Atom",
              "yt": "http://www.youtube.com/xml/schemas/2015"}
        now = datetime.now(timezone.utc)
        for entry in root.findall("a:entry", ns)[:10]:
            title = entry.findtext("a:title", "", ns)
            pub = entry.findtext("a:published", "", ns)
            try:
                age_h = round((now - datetime.fromisoformat(pub))
                              .total_seconds() / 3600, 1)
            except ValueError:
                age_h = None
            entries.append({
                "title": title,
                "video_id": entry.findtext("yt:videoId", "", ns),
                "published": pub,
                "age_hours": age_h,
                "matches_filter": (not show
                                   or show.lower() in title.lower()),
                "fresh_enough": age_h is not None and age_h <= 48,
            })
    except Exception as e:
        entries = [{"feed_error": str(e)}]
    with POD_LOCK:
        POD_CACHE["at"] = -1e9   # bust the cache so the answer is live
    try:
        best = fetch_latest_pod()
    except PodFeedDown:
        best = None
    if best:
        best = dict(best, published=best["published"].isoformat(),
                    playable=pod_playable(best["video_id"]),
                    stream_window=pod_stream_window(best["video_id"]),
                    fresh_enough=(datetime.now(timezone.utc)
                                  - best["published"]) <= timedelta(hours=48))
    return {
        "is_wednesday_board_time":
            datetime.now(timezone.utc).astimezone(BOARD_TZ).weekday() == 2,
        "channel_id": cid, "title_filter": show,
        "feed_entries": entries,
        "chosen_episode": best,
        "box_shown_now": bool(pod_box()),
        "cache": {"video": (POD_CACHE.get("video") or {}).get("video_id"),
                  "busy": bool(POD_CACHE.get("_busy"))},
        "note": "box needs: filter match + (published <48h "
                "OR stream_window upcoming/today, or unknown within 72h); any day; "
                "playable is info only; a refresh that fails keeps the last box",
    }


@app.route("/admin/pickem-check")
@admin_required
def pickem_check():
    """Why is there (or isn't there) a Skeeps pick 'em thread right now?
    Runs the week lookup fresh, past the hourly cache, and says what ESPN
    returned for the current Mon-Sun span."""
    now_local = datetime.now(timezone.utc).astimezone(BOARD_TZ)
    with WEEK_LOCK:
        previous = WEEK_CACHE.get("why")
        gm = fetch_week_michigan()
        WEEK_CACHE["game"] = gm
        WEEK_CACHE["at"] = time.monotonic()
        fresh = WEEK_CACHE.get("why")
    thread = None
    if gm:
        key = _pickem_key(gm)
        mid = get_setting(key)
        thread = {"setting": key,
                  "message_id": int(mid) if mid else None,
                  "url": url_for("message", message_id=int(mid)) if mid else None}
    if not gm and not fresh.get("events"):
        verdict = ("ESPN returned no games at all for this week, so the board "
                   "can't see Michigan's. That's a feed problem, not a bye. "
                   "Post the pick 'em by hand from the admin page; Saturday's "
                   "live feed will pick the same thread up and enter the final.")
    elif not gm:
        verdict = ("No thread is correct: no Michigan game in this Mon-Sun "
                   "span. It goes up on the Monday of the game's own week.")
    elif thread["message_id"]:
        verdict = "The thread exists."
    else:
        verdict = ("A game was found and no thread exists yet — it seeds on "
                   "the next load of the main board.")
    return app.response_class(json.dumps({
        "board_now": now_local.isoformat(timespec="seconds"),
        "weekday": now_local.strftime("%A"),
        "verdict": verdict,
        "game": gm,
        "thread": thread,
        "fresh_lookup": fresh,
        "previous_lookup": previous,
        "how_it_works": ("Skeeps posts on a main-board page load, not a clock: "
                         "Mon-Fri the week feed, Saturday the live feed. The "
                         "week lookup is cached for an hour."),
    }, indent=2, default=str), mimetype="application/json")


@app.route("/admin/pickem-seed", methods=["POST"])
@admin_required
def pickem_seed():
    """Post the week's pick 'em by hand, for when ESPN's week feed has
    nothing to say. Builds the same game record the feed would have, so
    Saturday's live feed finds the same thread (keyed by the game's local
    date), enters the final, and crowns the winner as usual."""
    opp = re.sub(r"\s+", " ", request.form.get("opponent", "")).strip()
    site = request.form.get("site", "home")
    day = request.form.get("date", "").strip()
    at = request.form.get("time", "").strip()
    try:
        local = datetime.strptime(f"{day} {at or '12:00'}", "%Y-%m-%d %H:%M") \
            .replace(tzinfo=BOARD_TZ)
    except ValueError:
        flash("Give the game's date as YYYY-MM-DD (and the time as HH:MM, if you know it).")
        return redirect(url_for("admin_pickem"))
    if not opp:
        flash("Who's the opponent?")
        return redirect(url_for("admin_pickem"))
    abbr = re.sub(r"[^A-Z]", "", opp.upper())[:4] or "OPP"
    us, them = {"abbreviation": "MICH", "name": "Michigan"}, \
               {"abbreviation": abbr, "name": opp}
    home, away = (us, them) if site == "home" else (them, us)
    gm = {"sport": "CFB",
          "away": away["abbreviation"], "home": home["abbreviation"],
          "away_name": away["name"], "home_name": home["name"],
          "away_score": "", "home_score": "", "status": "", "state": "pre",
          "date": local.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%MZ")}
    db = get_db()
    existed = get_setting(_pickem_key(gm))
    mid = seed_gameday_pickem(db, gm)
    if mid is None:
        flash("Couldn't post it — the Skeeps account is missing.")
        return redirect(url_for("admin_pickem"))
    if not at and not existed:
        # no kickoff given: leave it open, and Saturday's feed fills in
        # the real time so picks lock at the true kickoff
        db.execute("UPDATE games SET kickoff_at = NULL WHERE message_id = ?", (mid,))
        db.commit()
    flash("That thread was already up." if existed
          else f"Skeeps posted the {opp} pick 'em.")
    return redirect(url_for("message", message_id=mid))


@app.route("/admin/latency")
@admin_required
def latency_check():
    """Is the site slow? The last hour of page timings: percentiles, the
    slowest pages, where the time goes by route, and whether any of the
    external caches is mid-refresh."""
    import statistics
    cutoff = time.time() - 3600
    with LATENCY_LOCK:
        rows = [r for r in LATENCY if r[0] >= cutoff]
    ms = sorted(r[2] for r in rows)

    def pct(p):
        return ms[min(len(ms) - 1, int(len(ms) * p))] if ms else None

    by_route = {}
    for ts, path, dur, status in rows:
        route = re.sub(r"/\d+", "/N", path.split("?")[0])
        by_route.setdefault(route, []).append(dur)
    routes = sorted(
        ({"route": k, "requests": len(v), "median_ms": int(statistics.median(v)),
          "max_ms": max(v)} for k, v in by_route.items()),
        key=lambda x: -x["requests"])[:15]
    slowest = sorted(rows, key=lambda r: -r[2])[:25]
    now = time.monotonic()

    def cache_state(c):
        return {"age_s": None if c["at"] < 0 else int(now - c["at"]),
                "refreshing": bool(c.get("_busy"))}

    return app.response_class(json.dumps({
        "window": "last 60 minutes",
        "requests": len(ms),
        "p50_ms": pct(0.50), "p95_ms": pct(0.95), "max_ms": ms[-1] if ms else None,
        "slowest": [{"at": datetime.fromtimestamp(ts, timezone.utc).astimezone(BOARD_TZ)
                                .strftime("%H:%M:%S"), "path": p, "ms": d, "status": s}
                    for ts, p, d, s in slowest],
        "by_route": routes,
        "caches": {"scoreboard": cache_state(SCORE_CACHE),
                   "week_game": cache_state(WEEK_CACHE),
                   "slippery_rock": cache_state(SRU_CACHE),
                   "pod": cache_state(POD_CACHE),
                   "schedule": cache_state(SCHED_CACHE)},
        "threads": threading.active_count(),
        "note": ("Timings are the server's own work per request, not the network. "
                 "A page that is fast here and slow on a phone is the network or "
                 "the phone."),
    }, indent=2, default=str), mimetype="application/json")


@app.route("/admin/sru-check")
@admin_required
def sru_check():
    """One-off: does ESPN's D-II feed carry Slippery Rock today?"""
    with SRU_LOCK:
        SRU_CACHE["at"] = -1e9
    raw = fetch_slippery_rock()
    return {"found": bool(raw), "game": raw, "line_shown_now": slippery_rock_line(),
            "note": "the line renders on any day Slippery Rock plays"}


# ------------------------------------------------------------------- chat
#
# Deliberately memory-only: messages live in this process and nowhere else.
# No database writes, no logs, no search. The room holds the last 200
# messages; older ones cease to exist. A server restart empties the room.
# Requires a single worker process (see Dockerfile: --workers 1 --threads).

CHAT_MAX_MESSAGES = 200
CHAT_LOCK = threading.Lock()
CHAT_MESSAGES = deque(maxlen=CHAT_MAX_MESSAGES)
# Message ids start from the clock, not from 1, so they never go backwards
# across a restart. A tab that was open through a deploy asks for "since"
# the last id it drew; when ids restarted at 1 that tab heard nothing more
# until it was reloaded (a third of the room, the night of the Dickert
# deploy). Starting above every earlier id, the room just carries on.
CHAT_NEXT_ID = [int(time.time())]
CHAT_EPOCH = [1]      # bumped when an admin clears the room; clients wipe on change
CHAT_LAST_SEND = {}   # user_id -> monotonic time of last message (rate limit)
CHAT_PRESENCE = {}    # user_id -> (handle, monotonic time of last poll)
# How long after a tab's last ask its member still counts as in the room.
# A browser lets a tab nobody is looking at run its timer once a minute,
# so at thirty seconds every such tab blinked out of the roster and back
# in, twice a minute, and with seventy of them the roster was different
# on nearly every ask: every answer was a full one. Ninety seconds holds
# a once-a-minute tab steady.
CHAT_HERE = 90
SLOW_PARTS = ("names", "voice", "polls", "embeds")   # what rides the poll only when it changes
# A tweet link in the room unfolds into the tweet's words, in plain text:
# what it says, who said it, when. The board asks X's embed service once
# per tweet, in the background, takes the words out of the answer, and
# they ride along on the poll under "embeds" the way poll votes do, since
# the message is already on screen by then. No card, no script from X.
# Pictures unfold on the page itself; nothing to fetch.
CHAT_EMBEDS = {}      # message id -> the tweet in plain text
TWEET_CACHE = {}      # tweet id -> plain text (or None: asked, no answer)
TWEET_RE = re.compile(r"https?://(?:www\.|mobile\.)?(?:x\.com|twitter\.com)/[A-Za-z0-9_]+/status/(\d+)")
OEMBED = None         # tests put a stand-in for the embed call here: f(url) -> html or None


def _oembed(url):
    """The tweet's embed HTML from X, without its script tag."""
    if OEMBED is not None:
        return OEMBED(url)
    import requests
    r = requests.get("https://publish.twitter.com/oembed",
                     params={"url": url, "omit_script": "1", "dnt": "1", "hide_thread": "1"},
                     timeout=6, headers={"User-Agent": "TheVictorsBoard/1.0"})
    if r.status_code != 200:
        return None
    html = r.json().get("html") or ""
    return html.strip() or None


def _tweet_plain(html):
    """X's embed HTML as plain text: 'the words — Name (@handle), date'."""
    if not html:
        return None
    from html import unescape as _un
    m = re.search(r"<p[^>]*>(.*?)</p>(.*)", html, re.S)
    if not m:
        return None
    strip = lambda s: re.sub(r"[ \t]+", " ", _un(re.sub(r"<[^>]+>", "", re.sub(r"<br\s*/?>", "\n", s)))).strip()
    words = strip(m.group(1))
    tail = m.group(2)
    when = re.search(r"<a[^>]*>([^<]*)</a>\s*</blockquote>", tail)
    by = strip(re.sub(r"<a[^>]*>.*?</a>", "", tail, flags=re.S)).lstrip("—-– ").strip()
    out = words
    if by:
        out += "\n— " + by + (", " + _un(when.group(1)).strip() if when and when.group(1).strip() else "")
    return out[:1200] or None


def _unfold_tweet(msg_id, url, tweet_id):
    """Background: fetch the tweet's words and hang them on the message."""
    try:
        if tweet_id not in TWEET_CACHE:
            TWEET_CACHE[tweet_id] = _tweet_plain(_oembed(url))
            while len(TWEET_CACHE) > 500:
                TWEET_CACHE.pop(next(iter(TWEET_CACHE)))
        html = TWEET_CACHE[tweet_id]
    except Exception as e:
        print("oembed: %r" % (e,), flush=True)
        html = None
    if html:
        with CHAT_LOCK:
            if any(m["id"] == msg_id for m in CHAT_MESSAGES):
                CHAT_EMBEDS[msg_id] = html

@app.route("/chat")
@chat_required
def chat():
    return render_template("chat.html", voice=voice_enabled(),
                           ice=ice_servers() if voice_enabled() else [])


@app.route("/chat/messages")
@chat_required
def chat_messages():
    since = request.args.get("since", 0, type=int)
    user = current_user()
    now = time.monotonic()
    with CHAT_LOCK:
        CHAT_PRESENCE[user["id"]] = (user["handle"], now)
        for uid in [u for u, (_, t) in CHAT_PRESENCE.items() if now - t > 2 * CHAT_HERE]:
            del CHAT_PRESENCE[uid]
        names = sorted((h for h, t in CHAT_PRESENCE.values() if now - t < CHAT_HERE),
                       key=str.lower)
        msgs = [{k: v for k, v in m.items() if k not in ("at", "votes")}
                for m in CHAT_MESSAGES if m["id"] > since]
        # every live poll's votes ride along on every poll: a vote changes a
        # message the client already drew, so "since" can't carry it
        polls = {str(m["id"]): [[h, i] for h, i in m["votes"].items()]
                 for m in CHAT_MESSAGES if "poll" in m}
        live_ids = {m["id"] for m in CHAT_MESSAGES}
        for gone in [i for i in CHAT_EMBEDS if i not in live_ids]:
            del CHAT_EMBEDS[gone]
        embeds = {str(i): h for i, h in CHAT_EMBEDS.items()}
        epoch = CHAT_EPOCH[0]
        voice = voice_state(user["id"], now)
    # Every open tab asks every two seconds, and most of the time nothing
    # has changed. The answer carries a tag of its own content; a tab that
    # sends the tag back gets a 304 with no body instead of the whole
    # picture again. The heartbeat above still happened. This was the
    # largest line on the host's bandwidth meter.
    # In a busy room something is new on nearly every ask, so the 304 below
    # rarely applies; what made each answer heavy was the roster, sent again
    # with every new line. The slow-moving part (who's here, votes, voice,
    # unfolded tweets) carries a tag of its own: a tab that says which one
    # it holds ("have=") gets it again only when it has changed.
    # Each slow part has its own tag, so someone stepping into voice sends
    # the small voice picture to the room and not the whole roster with it.
    # "have" is the four tags a tab holds, in SLOW_PARTS order, dot-joined.
    slow = {"names": names, "voice": voice, "polls": polls, "embeds": embeds}
    tags = [hashlib.sha1(json.dumps(slow[k], sort_keys=True, separators=(",", ":")).encode()).hexdigest()[:8]
            for k in SLOW_PARTS]
    held = (request.args.get("have") or "").split(".")
    payload = {"messages": msgs, "online": len(names), "epoch": epoch, "slow": ".".join(tags)}
    for i, k in enumerate(SLOW_PARTS):
        if len(held) != len(SLOW_PARTS) or held[i] != tags[i]:
            payload[k] = slow[k]
    body = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    raw = hashlib.sha1(body.encode()).hexdigest()[:16]
    headers = {"ETag": '"%s"' % raw, "Cache-Control": "no-store"}
    # the proxies in front compress the answer and mark the tag weak on the
    # way out (W/"..."), so the tab sends back a different spelling of the
    # same tag; compare the tag itself, not its wrapping
    sent = {t.strip().removeprefix("W/").strip('"')
            for t in request.headers.get("If-None-Match", "").split(",")}
    if raw in sent:
        return "", 304, headers
    return app.response_class(body, mimetype="application/json", headers=headers)


# ------------------------------------------------------------ live voice
#
# Opt-in voice on top of the text room. Audio goes browser -> Cloudflare's
# relay (the Realtime SFU) -> browsers; this server only brokers sessions,
# so the app secret never reaches a member. Nothing is recorded anywhere.
# Without the two environment variables the voice link does not exist.
#
# Each member in voice holds one relay session. Listening pulls the talkers'
# tracks into it; talking publishes a mic track from it. Who is in voice,
# and who is talking, rides along on the chat poll like presence does.

VOICE_APP_ID = os.environ.get("CF_REALTIME_APP_ID")
VOICE_TOKEN = os.environ.get("CF_REALTIME_TOKEN")
VOICE_API = "https://rtc.live.cloudflare.com/v1/apps/%s"
VOICE_PEERS = {}       # user_id -> {handle, sid, pub, track, talking, admin, t}
VOICE_EPOCH = [1]      # bumped when an admin clears the room; clients drop out
# Voice is open once an admin has opened it (by coming in), and stays open
# until an admin closes it, or the room is cleared, or it has stood empty
# for two hours. Not "while an admin is in it": an admin's phone switching
# apps for a minute must not close voice on thirty people.
VOICE_OPEN = {"on": False, "empty_since": None}
VOICE_IDLE_CLOSE = 2 * 3600
VOICE_AWAY = 90        # seconds without a poll before a member is dropped


def voice_enabled():
    return bool(VOICE_APP_ID and VOICE_TOKEN)


# The relay for phones on cellular. Carriers block the direct path WebRTC
# tries first, so a phone on 5G can hear but nothing leaves its mic. A
# TURN server carries the sound instead. Cloudflare provides one on the
# Realtime account: a TURN key, made in the dashboard, hands out short-
# lived credentials, which the board fetches and passes to every page.
# Unset, pages get the STUN server alone, as before.
TURN_KEY_ID = os.environ.get("CF_TURN_KEY_ID")
TURN_KEY_TOKEN = os.environ.get("CF_TURN_KEY_TOKEN")
TURN_TTL = 24 * 3600          # how long a credential lives
TURN_REFRESH = 6 * 3600       # how often the board fetches a fresh one
STUN_ONLY = [{"urls": "stun:stun.cloudflare.com:3478"}]
_turn = {"servers": None, "at": 0}
_turn_lock = threading.Lock()


def _fetch_turn():
    """Fresh ICE servers from Cloudflare: STUN plus TURN with credentials."""
    import requests
    r = requests.post(
        "https://rtc.live.cloudflare.com/v1/turn/keys/%s/credentials/generate-ice-servers" % TURN_KEY_ID,
        json={"ttl": TURN_TTL}, timeout=10,
        headers={"Authorization": "Bearer " + TURN_KEY_TOKEN})
    r.raise_for_status()
    servers = r.json().get("iceServers")
    if not servers:
        raise ValueError("no iceServers in the TURN answer")
    return servers if isinstance(servers, list) else [servers]


def ice_servers():
    """What a page's connections use. With a TURN key: Cloudflare's servers,
    refreshed every six hours and good for twenty-four, so a fetch that
    fails leaves the last good set in place. Without: STUN only."""
    if not (TURN_KEY_ID and TURN_KEY_TOKEN):
        return STUN_ONLY
    now = time.time()
    if now - _turn["at"] > TURN_REFRESH:
        with _turn_lock:
            if now - _turn["at"] > TURN_REFRESH:
                try:
                    _turn["servers"] = _fetch_turn()
                    _turn["at"] = now
                except Exception as e:
                    # five minutes before the next try, whether or not there
                    # is a last good set: a bad key must not cost every chat
                    # page a round trip to Cloudflare
                    print("turn: %r" % (e,), flush=True)
                    _turn["at"] = now - TURN_REFRESH + 300
    return _turn["servers"] or STUN_ONLY


def _cf(path, body=None, method="POST"):
    """One call to the relay's connection API. Raises on anything but 200."""
    import requests
    r = requests.request(method, VOICE_API % VOICE_APP_ID + path, json=body,
                         headers={"Authorization": "Bearer " + VOICE_TOKEN},
                         timeout=10)
    r.raise_for_status()
    return r.json()


def voice_state(uid, now):
    """The room's voice picture for one poll; also this member's heartbeat."""
    if not voice_enabled():
        return None
    if uid in VOICE_PEERS:
        VOICE_PEERS[uid]["t"] = now
    for u in [u for u, p in VOICE_PEERS.items() if now - p["t"] > VOICE_AWAY]:
        del VOICE_PEERS[u]
    if VOICE_PEERS:
        VOICE_OPEN["empty_since"] = None
    elif VOICE_OPEN["on"]:
        if VOICE_OPEN["empty_since"] is None:
            VOICE_OPEN["empty_since"] = now
        elif now - VOICE_OPEN["empty_since"] > VOICE_IDLE_CLOSE:
            VOICE_OPEN["on"] = False
    return {
        "epoch": VOICE_EPOCH[0],
        # only while voice is open can members talk (or hear anything),
        # and only then do they see the word at all
        "open": voice_open(),
        "me": uid in VOICE_PEERS,
        "count": len(VOICE_PEERS),
        "talking": sorted((p["handle"] for p in VOICE_PEERS.values() if p["talking"]),
                          key=str.lower),
        "tracks": [{"sid": p["pub"], "track": p["track"], "handle": p["handle"]}
                   for u, p in VOICE_PEERS.items() if p["track"] and u != uid],
    }


def voice_open():
    return VOICE_OPEN["on"]


def _voice_me():
    user = current_user()
    return user, VOICE_PEERS.get(user["id"])


@app.route("/chat/voice/join", methods=["POST"])
@chat_required
def voice_join():
    if not voice_enabled():
        abort(404)
    user, me = _voice_me()
    if me:
        return {"ok": True, "sid": me["sid"]}
    # no cap on the room: the relay doesn't need one at this size, and the
    # night everyone shows up is the night it would matter
    try:
        sid = _cf("/sessions/new")["sessionId"]
    except Exception as e:
        print("relay: join: %r" % (e,), flush=True)
        return {"ok": False, "error": "the voice relay is not answering"}
    with CHAT_LOCK:
        VOICE_PEERS[user["id"]] = {"handle": user["handle"], "sid": sid,
                                   "pub": None,   # the mic's own relay session
                                   "track": None, "talking": False,
                                   "admin": bool(user["is_admin"]),
                                   "t": time.monotonic()}
        if user["is_admin"]:
            VOICE_OPEN["on"], VOICE_OPEN["empty_since"] = True, None
    return {"ok": True, "sid": sid}


@app.route("/chat/voice/close", methods=["POST"])
@chat_required
def voice_close():
    """An admin closes voice: everyone drops out, the word goes away."""
    user = current_user()
    if not user["is_admin"]:
        abort(403)
    with CHAT_LOCK:
        VOICE_PEERS.clear()
        VOICE_OPEN["on"] = False
        VOICE_EPOCH[0] += 1
    return {"ok": True}


@app.route("/chat/voice/publish", methods=["POST"])
@chat_required
def voice_publish():
    """The browser's offer with a mic transceiver -> the relay's answer.

    The mic gets a relay session of its own, apart from the one the member
    listens on. An iPhone that came in as a listener (which is everyone,
    now that listening is automatic) could negotiate the mic onto the
    listening connection and send nothing; a fresh connection that only
    ever sends is the shape that worked on the first night."""
    user, me = _voice_me()
    sdp, mid = request.form.get("sdp"), request.form.get("mid")
    if not (me and sdp and mid):
        return {"ok": False}
    if not (me["admin"] or voice_open()):
        return {"ok": False, "error": "an admin opens voice"}
    name = "mic-%d-%s" % (user["id"], secrets.token_hex(3))
    try:
        pub = _cf("/sessions/new")["sessionId"]
        d = _cf("/sessions/%s/tracks/new" % pub, {
            "sessionDescription": {"type": "offer", "sdp": sdp},
            "tracks": [{"location": "local", "mid": mid, "trackName": name}]})
    except Exception as e:
        print("relay: publish: %r" % (e,), flush=True)
        return {"ok": False, "error": "the voice relay is not answering"}
    with CHAT_LOCK:
        me["pub"], me["track"], me["talking"] = pub, name, True
    return {"ok": True, "sdp": d["sessionDescription"]["sdp"]}


@app.route("/chat/voice/pull", methods=["POST"])
@chat_required
def voice_pull():
    """Subscribe to talkers' tracks -> the relay's offer, to be answered."""
    user, me = _voice_me()
    if not me:
        return {"ok": False}
    try:
        wanted = json.loads(request.form.get("tracks") or "[]")
    except ValueError:
        wanted = []
    fresh = request.form.get("fresh") == "1"

    def remote(items):
        live = {(p["pub"], p["track"]) for p in VOICE_PEERS.values() if p["track"]}
        return [{"location": "remote", "sessionId": t["sid"], "trackName": t["track"]}
                for t in items if isinstance(t, dict)
                and (t.get("sid"), t.get("track")) in live
                and t["sid"] not in (me["sid"], me["pub"])]
    everyone = [{"sid": p["pub"], "track": p["track"]} for p in VOICE_PEERS.values() if p["track"]]
    tracks = remote(everyone if fresh else wanted)
    if not tracks:
        return {"ok": False}
    d = None
    if not fresh:
        try:
            d = _cf("/sessions/%s/tracks/new" % me["sid"], {"tracks": tracks})
            if not (d.get("sessionDescription") or {}).get("sdp"):
                print("relay: pull on %s came back without an offer: %r" % (me["sid"], d), flush=True)
                d = None   # an answer with no offer in it is no answer
        except Exception as e:
            print("relay: pull on %s: %r" % (me["sid"], e), flush=True)
            d = None   # the session may be gone from the relay: start over below
    if d is None:
        # A listening session that sat idle with no connection ever built on
        # it (the admin who opened the room before anyone talked) gets dropped
        # by the relay, and so does one whose connection failed. Rather than
        # fail every pull from then on, make a fresh session and put everyone
        # who is talking on it; the page rebuilds its side on "fresh".
        tracks = remote(everyone)
        try:
            sid = _cf("/sessions/new")["sessionId"]
            d = _cf("/sessions/%s/tracks/new" % sid, {"tracks": tracks})
            if not (d.get("sessionDescription") or {}).get("sdp"):
                raise ValueError("no offer in %r" % (d,))
        except Exception as e:
            print("relay: fresh pull: %r" % (e,), flush=True)
            return {"ok": False, "error": "the voice relay is not answering"}
        with CHAT_LOCK:
            me["sid"] = sid
        fresh = True
    sd = d.get("sessionDescription") or {}
    return {"ok": True, "sdp": sd.get("sdp"), "type": sd.get("type"), "fresh": fresh,
            "renegotiate": bool(d.get("requiresImmediateRenegotiation")),
            "tracks": [{"mid": t.get("mid"), "track": t.get("trackName"),
                        "sid": t.get("sessionId")} for t in d.get("tracks", [])]}


@app.route("/chat/voice/answer", methods=["POST"])
@chat_required
def voice_answer():
    user, me = _voice_me()
    sdp = request.form.get("sdp")
    if not (me and sdp):
        return {"ok": False}
    try:
        _cf("/sessions/%s/renegotiate" % me["sid"],
            {"sessionDescription": {"type": "answer", "sdp": sdp}}, method="PUT")
    except Exception as e:
        print("relay: answer: %r" % (e,), flush=True)
        return {"ok": False, "error": "the voice relay is not answering"}
    return {"ok": True}


@app.route("/chat/voice/talking", methods=["POST"])
@chat_required
def voice_talking():
    user, me = _voice_me()
    if not (me and me["track"]):
        return {"ok": False}
    with CHAT_LOCK:
        me["talking"] = request.form.get("on") == "1"
    return {"ok": True}


@app.route("/chat/voice/status", methods=["POST"])
@chat_required
def voice_status():
    """What the member's page sees of its own voice connections, kept on
    the peer for /admin/voice-check — the only way to debug a phone from
    here."""
    user, me = _voice_me()
    if not me:
        return {"ok": False}
    try:
        st = json.loads(request.form.get("s") or "{}")
    except ValueError:
        return {"ok": False}
    if isinstance(st, dict):
        with CHAT_LOCK:
            me["status"] = {k: (v if isinstance(v, (int, float, bool)) or v is None else str(v)[:120])
                            for k, v in list(st.items())[:20]}
            me["status_at"] = time.monotonic()
    return {"ok": True}


def disk_report():
    """What's on the data disk, in MB: the database and its log, the
    nightly snapshots, the uploads (pictures and clips apart), and what the
    disk has left. The disk filled once; this is how it's watched."""
    def mb(n):
        return round(n / 1e6, 1)

    def total(folder, exts=None):
        if not folder.exists():
            return 0
        return sum(p.stat().st_size for p in folder.iterdir()
                   if p.is_file() and (exts is None or p.suffix.lower() in exts))

    wal = DB_PATH.with_name(DB_PATH.name + "-wal")
    out = {"database": mb(DB_PATH.stat().st_size if DB_PATH.exists() else 0),
           "write_ahead_log": mb(wal.stat().st_size if wal.exists() else 0),
           "snapshots": mb(total(BACKUP_DIR)),
           "snapshot_count": len(list(BACKUP_DIR.glob("*"))) if BACKUP_DIR.exists() else 0,
           "pictures": mb(total(UPLOAD_DIR, ALLOWED_IMAGE_EXT)),
           "clips": mb(total(UPLOAD_DIR, ALLOWED_VIDEO_EXT)),
           "clip_count": sum(1 for p in UPLOAD_DIR.iterdir()
                             if p.suffix.lower() in ALLOWED_VIDEO_EXT) if UPLOAD_DIR.exists() else 0,
           "memos": mb(total(UPLOAD_DIR, ALLOWED_AUDIO_EXT))}
    try:
        st = os.statvfs(DATA_DIR)
        out["disk_size"] = mb(st.f_blocks * st.f_frsize)
        out["disk_free"] = mb(st.f_bavail * st.f_frsize)
    except OSError:
        pass
    return out


@app.route("/admin/lights")
@admin_required
def lights_check():
    """Which of the hosting-support values the running board can see.
    Names only, never values, plus any environment name that looks like a
    misspelling of one, so a typo in the dashboard shows up here."""
    wanted = ("KOFI_URL", "AMAZON_ASSOCIATE_TAG", "TICKETS_AFFILIATE_URL",
              "TICKETS_PROGRAM_NAME")
    seen = {k: bool(os.environ.get(k)) for k in wanted}
    lookalikes = sorted(k for k in os.environ
                        if k not in wanted and any(w in k.upper() for w in
                                                   ("KOFI", "AMAZON", "TICKET", "TIP_")))
    return {"set": [k for k, v in seen.items() if v],
            "not_set": [k for k, v in seen.items() if not v],
            "lookalike_names": lookalikes,
            "board_started": datetime.fromtimestamp(ASSET_VERSION, timezone.utc)
                             .astimezone(BOARD_TZ).strftime("%b %-d %-I:%M %p"),
            "footer_shows": {"tip": bool(TIP_URL), "amazon": bool(postmarkup.AMAZON_TAG),
                             "tickets": bool(TICKETS_URL)},
            "disk_mb": disk_report()}


@app.route("/admin/voice-check")
@admin_required
def voice_check():
    """Who is in voice and what each of their pages reports: the state of
    the listening and mic connections, how many talkers they've pulled,
    how many sound elements they hold, what the last pull said."""
    now = time.monotonic()
    peers = []
    for uid, p in VOICE_PEERS.items():
        peers.append({
            "handle": p["handle"], "admin": p["admin"],
            "talking": p["talking"], "has_mic_track": bool(p["track"]),
            "listen_session": p["sid"], "mic_session": p["pub"],
            "last_poll_s_ago": round(now - p["t"]),
            "page": p.get("status"),
            "page_report_s_ago": round(now - p["status_at"]) if p.get("status_at") else None,
        })
    return {
        "open": VOICE_OPEN["on"],
        "empty_for_s": round(now - VOICE_OPEN["empty_since"]) if VOICE_OPEN["empty_since"] else 0,
        "epoch": VOICE_EPOCH[0],
        "peers": sorted(peers, key=lambda x: x["handle"].lower()),
        "note": ("page.pc / page.pub are the browser's listening and mic connection "
                 "states (connected is good). page.pulled is how many talkers the page "
                 "has asked for; page.sounds how many it is holding; page.blocked how many "
                 "the phone refuses to play until a tap. page.last is the last pull: "
                 "whether the relay sent an offer. page.err is the last error, if any."),
    }


@app.route("/chat/voice/leave", methods=["POST"])
@chat_required
def voice_leave():
    user = current_user()
    with CHAT_LOCK:
        VOICE_PEERS.pop(user["id"], None)
    return {"ok": True}


# A live poll in the room: "/poll Do we beat Iowa? Yes, No, Nobody wins".
# The question runs to the first "?" or ":"; the options are comma-separated
# after it. No question mark and no options → the whole line is the question
# and it's a Yes/No. It is a chat message like any other: memory-only, gone
# with the room's window or a restart.
POLL_MAX_OPTIONS = 6


def parse_chat_poll(rest):
    rest = rest.strip()
    if not rest:
        return None
    cut = min([i + 1 for i in (rest.find("?"), rest.find(":")) if i >= 0] or [len(rest)])
    question, tail = rest[:cut].strip(), rest[cut:].strip()
    options = []
    for o in tail.split(","):
        o = " ".join(o.split())[:40]
        if o and o.lower() not in [x.lower() for x in options]:
            options.append(o)
    if len(options) < 2:
        question, options = rest[:200], ["Yes", "No"]
    return {"q": question.rstrip(":").strip()[:200], "options": options[:POLL_MAX_OPTIONS]}


@app.route("/chat/send", methods=["POST"])
@chat_required
def chat_send():
    text = (request.form.get("text") or "").strip()[:500]
    if not text:
        return {"ok": False}
    user = current_user()
    now = time.monotonic()
    with CHAT_LOCK:
        if now - CHAT_LAST_SEND.get(user["id"], -10) < 1.0:
            return {"ok": False, "error": "slow down"}
        CHAT_LAST_SEND[user["id"]] = now
        msg = {
            "id": CHAT_NEXT_ID[0],
            "handle": user["handle"],
            "text": text,
            "at": now,   # monotonic
            "time": datetime.now(timezone.utc).astimezone(BOARD_TZ)
                    .strftime("%I:%M %p").lstrip("0"),
        }
        poll = parse_chat_poll(text[6:]) if text[:6].lower() == "/poll " else None
        if poll:
            msg["poll"], msg["text"] = poll, ""
            msg["votes"] = {}   # handle -> option index, in voting order
        CHAT_MESSAGES.append(msg)
        CHAT_NEXT_ID[0] += 1
    tweet = TWEET_RE.search(text) if not poll else None
    if tweet:
        threading.Thread(target=_unfold_tweet, args=(msg["id"], tweet.group(0), tweet.group(1)), daemon=True).start()
    return {"ok": True}


@app.route("/chat/vote", methods=["POST"])
@chat_required
def chat_vote():
    mid = request.form.get("id", type=int)
    choice = request.form.get("option", type=int)
    user = current_user()
    with CHAT_LOCK:
        poll = next((m for m in CHAT_MESSAGES if m["id"] == mid and "poll" in m), None)
        if poll is None or choice is None or not 0 <= choice < len(poll["poll"]["options"]):
            return {"ok": False}
        # tap your own choice again to take the vote back; a new choice replaces it
        if poll["votes"].get(user["handle"]) == choice:
            del poll["votes"][user["handle"]]
        else:
            poll["votes"].pop(user["handle"], None)
            poll["votes"][user["handle"]] = choice
    return {"ok": True}


@app.route("/admin/chat/hours", methods=["POST"])
@admin_required
def chat_hours():
    """Open the room for a stretch, for good, or shut it now."""
    hours = (request.form.get("hours") or "").strip()
    if hours == "always":
        set_setting("chat_open_until", "always")
    elif hours == "0":
        set_setting("chat_open_until", "")
        chat_empty()
        CHAT_WAS_OPEN[0] = False
    else:
        try:
            h = float(hours)
        except ValueError:
            abort(400)
        if not 0 < h <= 72:
            abort(400)
        until = datetime.now(timezone.utc) + timedelta(hours=h)
        set_setting("chat_open_until", until.replace(tzinfo=None).isoformat(timespec="seconds"))
    get_db().commit()
    return {"ok": True, "until": chat_till_words(chat_until())}


@app.route("/chat/clear", methods=["POST"])
@chat_required
def chat_clear():
    user = current_user()
    if not user["is_admin"]:
        abort(403)
    with CHAT_LOCK:
        CHAT_MESSAGES.clear()
        CHAT_MESSAGES.append({
            "id": CHAT_NEXT_ID[0],
            "sys": True,
            "text": f"— the room was cleared by {user['handle']} —",
            "time": datetime.now(timezone.utc).astimezone(BOARD_TZ)
                    .strftime("%I:%M %p").lstrip("0"),
        })
        CHAT_NEXT_ID[0] += 1
        CHAT_EPOCH[0] += 1
        CHAT_EMBEDS.clear()
        VOICE_PEERS.clear()    # the voice room empties with the text room
        VOICE_OPEN["on"] = False
        VOICE_EPOCH[0] += 1
    return {"ok": True}


GUEST_MAX = 200     # characters in a guestbook line
GUEST_GAP = 60      # seconds between one member's lines
GUEST_LAST = {}     # user id -> when they last signed


@app.route("/guestbook", methods=["GET", "POST"])
def guestbook():
    """The 1995 home page's guestbook: a line from a member, kept in its own
    table so it is never a post: not on the board, in search, or in a feed."""
    db = get_db()
    u = current_user()
    if request.method == "POST":
        if u is None:
            flash("Please log in first.")
            return redirect(url_for("login", next=request.path))
        if u["is_banned"]:
            abort(403)
        text = " ".join((request.form.get("text") or "").split())[:GUEST_MAX]
        now = time.monotonic()
        if text and now - GUEST_LAST.get(u["id"], -1e9) >= GUEST_GAP:
            GUEST_LAST[u["id"]] = now
            db.execute("INSERT INTO guestbook (user_id, handle, text, created_at) VALUES (?, ?, ?, ?)",
                       (u["id"], u["handle"], text, now_utc_iso()))
            db.commit()
        return redirect(url_for("guestbook"))
    entries = db.execute("SELECT * FROM guestbook ORDER BY created_at DESC, id DESC LIMIT 300").fetchall()
    return render_template("guestbook.html", entries=entries)


@app.route("/guestbook/<int:entry_id>/delete", methods=["POST"])
@admin_required
def guestbook_delete(entry_id):
    db = get_db()
    db.execute("DELETE FROM guestbook WHERE id = ?", (entry_id,))
    db.commit()
    return redirect(url_for("guestbook"))


SECRET_THEMES = ("1995", "geriatric")


def theme_switch(name):
    """A page that flips one of the unlinked themes on in the browser and
    goes home; a second visit puts back what was before. What was before is
    never another unlinked theme, or two of them could trap a visitor."""
    return ("""<!doctype html><meta charset="utf-8"><title>%(name)s</title><script>
try {
  var t = localStorage.getItem("theme"), secret = %(secret)s;
  if (t === "%(name)s") {
    var was = localStorage.getItem("theme_before");
    if (was && secret.indexOf(was) < 0) localStorage.setItem("theme", was); else localStorage.removeItem("theme");
  } else {
    if (!t) localStorage.removeItem("theme_before");
    else if (secret.indexOf(t) < 0) localStorage.setItem("theme_before", t);
    localStorage.setItem("theme", "%(name)s");
  }
} catch (e) {}
location.replace("/");
</script>""" % {"name": name, "secret": json.dumps(SECRET_THEMES)}, 200, {"Cache-Control": "no-store"})


@app.route("/1995")
def y1995():
    """The fourth theme: the board as a free home page of 1995."""
    return theme_switch("1995")


@app.route("/geriatric")
def geriatric():
    """The fifth theme, ajs's idea: enormous type, and a whiteboard saying
    what day it is and whether the Lions are home or away."""
    return theme_switch("geriatric")


@app.route("/titties")
def titties():
    """MasterBates asked for a titties board. These are tits: great, blue,
    crested and so on, with bird-guide captions. The words live in
    birds.json with each photo's credit. Unlisted."""
    birds = json.loads((APP_DIR / "birds.json").read_text())
    for b in birds:
        b["lic_url"] = ("https://creativecommons.org/publicdomain/zero/1.0/" if b["lic"] == "CC0"
                        else "https://creativecommons.org/licenses/by/4.0/")
    return render_template("titties.html", birds=birds)


SIGN_TEAMS = (
    ("THE LIONS", "football/nfl/teams/det", "8", True),
    ("MICHIGAN FOOTBALL", "football/college-football/teams/130", "130", False),
    ("MICHIGAN BASKETBALL", "basketball/mens-college-basketball/teams/130", "130", False),
)
SIGN_CACHE = {"at": -1e9, "games": []}
SIGN_LOCK = threading.Lock()


def fetch_sign_games():
    """Each team's current game from ESPN: the last one until the next comes
    round. A team with nothing scheduled, or that won't answer, is left off."""
    import requests
    out = []
    for team, path, tid, plural in SIGN_TEAMS:
        try:
            evs = requests.get("https://site.api.espn.com/apis/site/v2/sports/" + path,
                               timeout=5).json()["team"].get("nextEvent")
            if not evs:
                continue
            comp = evs[0]["competitions"][0]
            us = next(c for c in comp["competitors"] if c["team"]["id"] == tid)
            them = next(c for c in comp["competitors"] if c["team"]["id"] != tid)
            out.append({"team": team, "plural": plural,
                        "at": datetime.fromisoformat(evs[0]["date"].replace("Z", "+00:00")),
                        "timed": comp.get("timeValid", True),
                        "state": comp["status"]["type"]["state"],
                        "home": None if comp.get("neutralSite") else us["homeAway"] == "home",
                        "opponent": them["team"].get("shortDisplayName") or them["team"]["displayName"]})
        except Exception as e:
            print("sign: %s: %r" % (team, e), flush=True)
    return out


def sign_line(gm, now):
    """One game in whiteboard words, or None once it's old news."""
    at, today = gm["at"].astimezone(BOARD_TZ), now.astimezone(BOARD_TZ).date()
    days = (at.date() - today).days
    if gm["state"] == "in":
        when = ("ARE" if gm["plural"] else "IS") + " PLAYING RIGHT NOW"
    elif gm["state"] == "post":
        if days not in (0, -1):
            return None
        when = "PLAYED " + ("TODAY" if days == 0 else "LAST NIGHT" if at.hour >= 17 else "YESTERDAY")
    elif days < 0:
        return None
    else:
        day = ("TODAY" if days == 0 else "TOMORROW" if days == 1
               else "ON " + (at.strftime("%A") if days < 7 else at.strftime("%B ") + str(at.day)).upper())
        when = ("PLAY " if gm["plural"] else "PLAYS ") + day
        if gm["timed"]:
            when += at.strftime(" AT %-I:%M %p")
    return {"team": gm["team"], "when": when, "opponent": " (%s)" % gm["opponent"].upper(),
            "where": "NEITHER" if gm["home"] is None else "HOME" if gm["home"] else "AWAY"}


@app.route("/geriatric/sign")
def geriatric_sign():
    now = datetime.now(timezone.utc)
    here = now.astimezone(BOARD_TZ)
    games = refresh_cache(SIGN_CACHE, SIGN_LOCK, "games", 600, fetch_sign_games) or []
    return {"day": here.strftime("%A, %B ").upper() + str(here.day), "year": str(here.year),
            "late": here.hour >= 20 or here.hour < 5,
            "games": [ln for ln in (sign_line(gm, now) for gm in games) if ln]}, 200, {"Cache-Control": "no-store"}


@app.route("/links")
def links_page():
    """The must-know list, each site called for what it says right now.
    The fetching happens in the background; the page never waits."""
    data = json.loads(linkpage.LINKS_FILE.read_text())
    linkpage.ensure_fresh()
    sites = [dict(s, meta=linkpage.picture(s)) for s in data["sites"]]
    sites.sort(key=lambda s: not s.get("new"))   # the new one leads
    return render_template("links.html", sites=sites)


@app.route("/links/logo/<path:filename>")
def links_logo(filename):
    """A site's logo, as the board saved it from the site itself."""
    r = send_from_directory(linkpage.LOGO_DIR, filename)
    r.headers["Cache-Control"] = "public, max-age=86400"
    return r


@app.route("/story")
def story():
    """The rescue case study — fully unlisted, no links anywhere.
    Stats are queried live so the page proves itself."""
    db = get_db()
    members = db.execute("SELECT COUNT(*) c FROM users").fetchone()["c"]
    messages = db.execute("SELECT COUNT(*) c FROM messages").fetchone()["c"]
    yesterday = (datetime.now(timezone.utc).astimezone(BOARD_TZ)
                 - timedelta(days=1)).strftime("%Y-%m-%d")
    row = db.execute("SELECT pageviews FROM traffic WHERE day = ?",
                     (yesterday,)).fetchone()
    hof = db.execute("SELECT COUNT(*) c FROM messages"
                     " WHERE hof_at IS NOT NULL").fetchone()["c"]
    games = db.execute("SELECT COUNT(*) c FROM polls").fetchone()["c"] \
        + db.execute("SELECT COUNT(*) c FROM games").fetchone()["c"]
    photos = sum(1 for p in UPLOAD_DIR.glob("*") if p.is_file())

    def count(sql):
        """The showcase page must never 500 on a table that isn't there."""
        try:
            return get_db().execute(sql).fetchone()[0] or 0
        except sqlite3.Error:
            return 0

    arcade = (count("SELECT COALESCE(SUM(games), 0) FROM bowl_scores")
              + count("SELECT COALESCE(SUM(games), 0) FROM stadium_scores"))
    launched = datetime(2026, 8, 3, tzinfo=BOARD_TZ)
    days_live = (datetime.now(timezone.utc).astimezone(BOARD_TZ)
                 - launched).days
    # the whole life of the board, a day at a time, up to yesterday
    today = datetime.now(timezone.utc).astimezone(BOARD_TZ).strftime("%Y-%m-%d")
    life = [dict(r) for r in db.execute(
        "SELECT day, pageviews FROM traffic WHERE day < ? ORDER BY day", (today,))]
    life_max = max((c["pageviews"] for c in life), default=1)
    peak = max(life, key=lambda c: c["pageviews"]) if life else None
    # Michigan game days, to tick on the chart
    gamedays = set()
    for r in db.execute("SELECT kickoff_at FROM games WHERE kickoff_at IS NOT NULL"):
        try:
            gamedays.add(datetime.fromisoformat(r["kickoff_at"].replace("Z", "+00:00"))
                         .astimezone(BOARD_TZ).strftime("%Y-%m-%d"))
        except ValueError:
            pass
    # members, cumulative, on the same days
    joined = {}
    for r in db.execute("SELECT substr(created_at, 1, 10) d, COUNT(*) c"
                        " FROM users GROUP BY d"):
        joined[r["d"]] = r["c"]
    running, roster = 0, []
    before = sum(c for d, c in joined.items() if life and d < life[0]["day"])
    running = before
    for c in life:
        running += joined.get(c["day"], 0)
        roster.append(running)
    loc = (APP_DIR / "app.py").read_text().count("\n")
    try:
        log = json.loads((APP_DIR / "changelog.json").read_text())
    except (OSError, ValueError):
        log = []
    changes = len(log)
    # changes shipped per week, oldest first
    by_week = {}
    for e in log:
        try:
            d = datetime.strptime(e.get("day", ""), "%Y-%m-%d")
        except ValueError:
            continue
        key = (d - timedelta(days=d.weekday())).strftime("%Y-%m-%d")
        by_week[key] = by_week.get(key, 0) + 1
    ship = [{"week": k, "n": by_week[k]} for k in sorted(by_week)]
    try:
        receipts_n = sum(len(g["receipts"]) for g in
                         json.loads((APP_DIR / "receipts.json").read_text())["games"])
    except (OSError, ValueError, KeyError):
        receipts_n = 0
    return render_template("story.html", members=members, messages=messages,
                           pageviews=row["pageviews"] if row else 0,
                           hof=hof, games=games, photos=photos, arcade=arcade,
                           days_live=days_live, life=life, life_max=life_max,
                           peak=peak, gamedays=gamedays, roster=roster,
                           ship=ship, loc=loc, changes=changes,
                           receipts_n=receipts_n)


@app.route("/thanks")
def thanks():
    """The thank-you page: the M, confetti, the flag, and the fight song on
    a tap. No words. Unlisted, like /story."""
    return render_template("thanks.html", has_song=SONG_FILE.exists())


SPEECH_CAST = {"at": -1e9, "cast": []}


def speech_cast():
    """Everyone who has posted, in order of first appearance, with how much.
    Worked out at most every ten minutes."""
    now = time.monotonic()
    if now - SPEECH_CAST["at"] > 600:
        SPEECH_CAST["cast"] = [dict(r) for r in get_db().execute(
            "SELECT u.handle, COUNT(*) AS posts, MIN(m.created_at) AS first"
            " FROM messages m JOIN users u ON u.id = m.user_id"
            " WHERE u.is_banned = 0 GROUP BY u.id ORDER BY first, u.id").fetchall()]
        SPEECH_CAST["at"] = now
    return SPEECH_CAST["cast"]


@app.route("/speech")
def speech():
    """The Poster of the Year's acceptance speech, as the end credits of a
    film: a few billed names, then every poster on the board in order of
    appearance, then the jokes. The words live in speech.json. Unlisted."""
    data = json.loads((APP_DIR / "speech.json").read_text())
    winner = data.get("winner", "").lower()
    cast = [c for c in speech_cast() if c["handle"].lower() != winner]
    stars = sorted(cast, key=lambda c: -c["posts"])[:int(data.get("starring") or 0)]
    billed = {c["handle"] for c in stars}
    # the music: a song an admin uploaded for the credits, for members;
    # otherwise the fight song the board already carries
    song, own = None, False
    if SPEECH_SONG.exists() and current_user() is not None:
        song, own = url_for("speech_song", v=int(SPEECH_SONG.stat().st_mtime)), True
    elif SONG_FILE.exists():
        song = url_for("static", filename="victors.mp3")
    return render_template("speech.html", s=data, stars=stars,
                           cast=[c for c in cast if c["handle"] not in billed],
                           song=song, own_song=own, has_own=SPEECH_SONG.exists())


# The credits' own music is uploaded by an admin and kept on the board's disk,
# never in the code. Members only; a logged-out visitor gets the fight song.
SPEECH_SONG = DATA_DIR / "speech-song.mp3"
SPEECH_SONG_MAX = 20 * 1024 * 1024


@app.route("/speech/song", methods=["GET", "POST"])
def speech_song():
    u = current_user()
    if request.method == "POST":
        if u is None or not u["is_admin"]:
            abort(403)
        if request.form.get("remove"):
            SPEECH_SONG.unlink(missing_ok=True)
            return redirect(url_for("speech"))
        f = request.files.get("song")
        blob = f.read(SPEECH_SONG_MAX + 1) if f and f.filename else b""
        # an MP3 starts with an ID3 tag or a frame sync
        if not blob or len(blob) > SPEECH_SONG_MAX or not (blob[:3] == b"ID3" or (blob[0] == 0xFF and blob[1] & 0xE0 == 0xE0)):
            flash("That needs to be an MP3 of 20 MB or less.")
            return redirect(url_for("speech"))
        SPEECH_SONG.write_bytes(blob)
        return redirect(url_for("speech"))
    if u is None or not SPEECH_SONG.exists():
        abort(404)
    return send_file(SPEECH_SONG, mimetype="audio/mpeg", conditional=True, max_age=30 * 86400)


# ------------------------------------------------------------ the album
#
# Members' photos of the year, as a page. The list (post number, caption,
# section) is kept in the settings table and edited by an admin on the page
# itself, never in the code: the code is public and some of these are
# people's families. Each picture is read from its post when the page is
# drawn, so a photo its owner takes down leaves the album too.

ALBUM_FIRST = 2026
# Picture hosts members use. A photo kept there is copied onto the board's own
# disk, so the album doesn't lose it when the host does. Only these: the
# address comes from a post, and the server shouldn't fetch just anything.
ALBUM_HOSTS = ("https://i.ibb.co/", "https://i.imgur.com/")
ALBUM_TRIED = {}      # address -> when a copy was last attempted
ALBUM_DIR = DATA_DIR / "album"
ALBUM_LINE = re.compile(r"^(\d+)(?:\.(\d+))?(\s+members)?\s*(?:\|\s*(.*))?$")
ALBUM_WIDTH = {"": 760, "big": 1400}   # on the wall; the cover and each section's first
ALBUM_SIZES = {}      # thumbnail name -> (width, height)


def post_pictures(row):
    """Every picture a post shows, in order: those in the body, then the
    one attached. The board's own come back as /uploads/ paths."""
    urls = [u for u in postmarkup.URL_RE.findall(row["body"] or "") if postmarkup.IMAGE_RE.match(u)]
    if re.search(r"\.(?:gif|jpe?g|png|webp)(?:\?\S*)?$", row["image_url"] or "", re.I):
        urls.append(row["image_url"])
    return [re.sub(r"^https?://[^/]+(?=/uploads/[0-9a-f]+\.\w+$)", "", u) for u in urls]


def album_key(year):
    return "album_%d" % year


def album_years():
    """The years that have an album, newest first."""
    return sorted((int(r["key"][6:]) for r in get_db().execute(
        "SELECT key FROM settings WHERE key GLOB 'album_[0-9][0-9][0-9][0-9]' AND trim(value) != ''")), reverse=True)


def album_copy(url):
    """The name a copy of an outside photo goes by, or None if the host
    isn't one we copy from."""
    return hashlib.sha1(url.encode()).hexdigest()[:16] + ".jpg" if url.startswith(ALBUM_HOSTS) else None


def album_fetch(url):
    """Copy an outside photo in with the uploads, where the backups find it,
    sized like one and without the camera's data."""
    import io
    import requests
    from PIL import Image, ImageOps
    with requests.get(url, timeout=12, stream=True, allow_redirects=False) as r:
        r.raise_for_status()
        blob = r.raw.read(15_000_001, decode_content=True)
    if r.status_code != 200 or len(blob) > 15_000_000:
        raise ValueError("status %d, %d bytes" % (r.status_code, len(blob)))
    with IMG_WORK:
        img = Image.open(io.BytesIO(blob))
        img.draft("RGB", (1600, 1600))
        img = ImageOps.exif_transpose(img).convert("RGB")
        img.thumbnail((1600, 1600))
        tmp = UPLOAD_DIR / (".%s.tmp" % secrets.token_hex(6))
        img.save(tmp, "JPEG", quality=88)
        tmp.replace(UPLOAD_DIR / album_copy(url))


def album_read(year):
    """A year's list, matched to the posts: (cover, sections, problems).
    Every picture is here; the caller decides who may see which."""
    cover, sections, problems, wanted = None, [], [], []
    for raw in (get_setting(album_key(year)) or "").splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.startswith("#"):
            sections.append({"title": line.lstrip("# "), "pics": []})
            continue
        m = ALBUM_LINE.match(line)
        if m is None:
            problems.append(line[:40])
            continue
        wanted.append((line, sections[-1] if sections else None, int(m[1]), int(m[2] or 0), bool(m[3]), (m[4] or "").strip()))
    rows, ids = {}, sorted({w[2] for w in wanted})
    for i in range(0, len(ids), 400):
        part = ids[i:i + 400]
        rows.update((r["id"], r) for r in get_db().execute(
            "SELECT id, author_name, alias, body, image_url FROM messages WHERE chat_only = 0 AND id IN (%s)"
            % ",".join("?" * len(part)), part))
    for line, section, mid, nth, members, says in wanted:
        pics = post_pictures(rows[mid]) if mid in rows else []
        pics = pics[nth - 1:nth] if nth else pics
        if not pics:
            problems.append(line.split("|")[0].strip())
        for k, url in enumerate(pics):      # a caption is said once, under the first
            far, copy = None, album_copy(url)
            if copy and (UPLOAD_DIR / copy).exists():
                url = "/uploads/" + copy
            elif copy:
                far = url
            pic = {"id": mid, "name": rows[mid]["alias"] or rows[mid]["author_name"], "says": says if k == 0 else "",
                   "members": members, "url": url, "src": url, "far": far, "w": None, "h": None}
            name = url.rsplit("/", 1)[1] if url.startswith("/uploads/") else None
            if name:
                pic["src"] = url_for("album_pic", name=name)
                pic["w"], pic["h"] = ALBUM_SIZES.get(name) or (None, None)
            if section is not None:
                section["pics"].append(pic)
            elif cover is None:
                cover = pic
    return cover, sections, problems


def album_thumb(name, size=""):
    """The album's own smaller copy of an upload, made once and kept on disk."""
    from PIL import Image, ImageOps
    out, width = ALBUM_DIR / (name + size + ".webp"), ALBUM_WIDTH[size]
    if not out.exists():
        ALBUM_DIR.mkdir(exist_ok=True)
        with IMG_WORK:
            if not out.exists():     # made while this one waited its turn
                img = Image.open(UPLOAD_DIR / name)
                img.draft("RGB", (width, width))
                img = ImageOps.exif_transpose(img).convert("RGB")
                img.thumbnail((width, width * 2))
                tmp = out.with_suffix(".%s.tmp" % secrets.token_hex(4))
                img.save(tmp, "WEBP", quality=74)
                tmp.replace(out)
    if name not in ALBUM_SIZES:
        with Image.open(out) as img:
            ALBUM_SIZES[name] = img.size
    return out


def album_warm(names, far=()):
    """Copy in the photos kept elsewhere, and make the small copies ahead of
    the crowd, gently."""
    for url in far:
        try:
            album_fetch(url)
            album_thumb(album_copy(url))
            ALBUM_SEEN["at"] = -1e9
        except Exception as e:
            print("album: %s: %r" % (url[:80], e), flush=True)
    for name in names:
        try:
            album_thumb(name)
        except Exception as e:
            print("album: %s: %r" % (name, e), flush=True)
        time.sleep(0.05)


@app.route("/album")
def album_latest():
    """The newest album. Each year keeps its own address."""
    return redirect(url_for("album", year=(album_years() or [ALBUM_FIRST])[0]))


@app.route("/album/<int:year>", methods=["GET", "POST"])
def album(year):
    """Victors Board, The Album, a year of it. Photos marked "members"
    (people and their families) are for members; everyone else is told how
    many."""
    if not ALBUM_FIRST <= year <= datetime.now(timezone.utc).year + 1:
        abort(404)
    u = current_user()
    if request.method == "POST":
        if u is None or not u["is_admin"]:
            abort(403)
        set_setting(album_key(year), (request.form.get("album") or "").replace("\r\n", "\n")[:200_000])
        ALBUM_SEEN["at"] = -1e9
    cover, sections, problems = album_read(year)
    every = ([cover] if cover else []) + [p for s in sections for p in s["pics"]]
    cold = [n for n in dict.fromkeys(p["url"].rsplit("/", 1)[1] for p in every if p["url"].startswith("/uploads/"))
            if n not in ALBUM_SIZES]
    now = time.monotonic()
    far = [p["far"] for p in every if p["far"] and now - ALBUM_TRIED.get(p["far"], -1e9) > 3600]
    ALBUM_TRIED.update((f, now) for f in far)
    if (cold or far) and ALBUM_WARMING.acquire(blocking=False):
        def run():
            try:
                album_warm(cold, far)
            finally:
                ALBUM_WARMING.release()
        threading.Thread(target=run, daemon=True).start()
    if request.method == "POST":
        return redirect(url_for("album", year=year))
    held = 0
    if u is None:
        held = sum(p["members"] for p in every)
        cover = None if cover and cover["members"] else cover
        for s in sections:
            s["pics"] = [p for p in s["pics"] if not p["members"]]
    if not every and not (u and u["is_admin"]):
        abort(404)
    for s in sections:
        # a wide photo opens its section across the page; the rest go on the wall
        first = s["pics"][0] if s["pics"] else None
        s["lead"] = s["pics"].pop(0) if first and first["w"] and first["w"] > first["h"] else None
    for p in [cover] + [s["lead"] for s in sections]:
        if p and p["url"].startswith("/uploads/"):
            p["src"] += "?size=big"
    return render_template("album.html", cover=cover, sections=[s for s in sections if s["pics"] or s["lead"]], held=held,
                           year=year, others=[y for y in album_years() if y != year],
                           problems=problems, raw=get_setting(album_key(year)) or "")


ALBUM_WARMING = threading.Lock()
ALBUM_SEEN = {"at": -1e9, "by": {}}   # picture -> members only?


@app.route("/album/pic/<name>")
def album_pic(name):
    """One small copy, for a picture that is in the album, to someone who
    may see it."""
    now = time.monotonic()
    if now - ALBUM_SEEN["at"] > 60:      # a page asks for a hundred of these at once
        by = {}
        for year in album_years():
            cover, sections, _ = album_read(year)
            for p in ([cover] if cover else []) + [p for s in sections for p in s["pics"]]:
                by[p["url"]] = by.get(p["url"], True) and p["members"]
        ALBUM_SEEN.update(at=now, by=by)
    members = ALBUM_SEEN["by"].get("/uploads/" + name)
    if members is None or (members and current_user() is None):
        abort(404)
    try:
        path = album_thumb(name, "big" if request.args.get("size") == "big" else "")
    except Exception:
        return redirect(url_for("uploads", filename=name))
    resp = send_file(path, mimetype="image/webp", max_age=30 * 86400)
    if members:
        resp.cache_control.public = False
        resp.cache_control.private = True
    return resp


@app.route("/receipts")
def receipts():
    """The season's red flags, each tied to the post that called it at the
    time. The list lives in receipts.json; the one running number — how
    often the board has said the words — is counted live."""
    data = json.loads((APP_DIR / "receipts.json").read_text())
    db = get_db()
    fired = db.execute(
        "SELECT COUNT(*) c FROM messages"
        " WHERE lower(subject) LIKE '%fire kyle whittingham%'").fetchone()["c"]
    first = db.execute(
        "SELECT created_at FROM messages"
        " WHERE lower(subject) LIKE 'fire kyle whittingham%'"
        " ORDER BY created_at LIMIT 1").fetchone()
    first_when = None
    if first:
        dt = datetime.fromisoformat(first["created_at"].replace("Z", "+00:00"))
        first_when = dt.astimezone(BOARD_TZ).strftime("%b %-d at %-I:%M %p")
    games = data["games"]
    total = 0
    for gm in games:
        total += len(gm["receipts"])
        gm["running"] = total
    wins = sum(1 for gm in games if gm["result"] == "W")
    losses = sum(1 for gm in games if gm["result"] == "L")
    return render_template("receipts.html", before=data["before"], games=games,
                           total=total, record="%d–%d" % (wins, losses),
                           fired=fired, first_when=first_when,
                           most=max(len(gm["receipts"]) for gm in games))


# ---------------------------------------------------------- Victard Bowl
#
# A pixel football game (static canvas JS) for members. The only server
# work is handing it Michigan's schedule so the opponents are real.

SCHED_URL = ("https://site.api.espn.com/apis/site/v2/sports/football/"
             "college-football/teams/130/schedule")     # 130 = Michigan
SCHED_CACHE = {"at": -1e9, "games": None}
SCHED_LOCK = threading.Lock()
FALLBACK_SCHEDULE = [
    {"name": "Western Michigan", "abbr": "WMU", "home": True},
    {"name": "Oklahoma", "abbr": "OU", "home": True},
    {"name": "Central Michigan", "abbr": "CMU", "home": True},
    {"name": "Nebraska", "abbr": "NEB", "home": False},
    {"name": "Wisconsin", "abbr": "WIS", "home": True},
    {"name": "USC", "abbr": "USC", "home": False},
    {"name": "Washington", "abbr": "WASH", "home": True},
    {"name": "Michigan State", "abbr": "MSU", "home": False},
    {"name": "Purdue", "abbr": "PUR", "home": True},
    {"name": "Northwestern", "abbr": "NW", "home": False},
    {"name": "Maryland", "abbr": "MD", "home": False},
    {"name": "Ohio State", "abbr": "OSU", "home": True},
]


def fetch_michigan_schedule():
    """Michigan's regular-season opponents in order, from ESPN's team
    schedule feed; the fallback list if that fails."""
    import requests
    try:
        data = requests.get(SCHED_URL, timeout=6).json()
        games = []
        for ev in data.get("events", []):
            comp = ev["competitions"][0]
            them = next(c for c in comp["competitors"] if c["team"].get("id") != "130")
            us = next(c for c in comp["competitors"] if c["team"].get("id") == "130")
            games.append({
                "name": them["team"].get("shortDisplayName")
                        or them["team"].get("displayName", "Opponent"),
                "abbr": them["team"].get("abbreviation", "OPP"),
                "home": us.get("homeAway") == "home",
            })
        return games or FALLBACK_SCHEDULE
    except Exception:
        return FALLBACK_SCHEDULE


def michigan_schedule():
    return refresh_cache(SCHED_CACHE, SCHED_LOCK, "games", 86400,
                         fetch_michigan_schedule)


@app.route("/bowl")
@login_required
def bowl():
    # Note that they looked. A row here with games = 0 is somebody who
    # opened the thing and never finished a game — invisible on the
    # leaderboard, which is the point, but worth knowing about.
    db = get_db()
    uid = current_user()["id"]
    now = now_utc_iso()
    db.execute("INSERT OR IGNORE INTO bowl_scores (user_id, updated_at)"
               " VALUES (?, ?)", (uid, now))
    db.execute("UPDATE bowl_scores SET opens = opens + 1,"
               " first_at = COALESCE(first_at, ?), last_at = ?"
               " WHERE user_id = ?", (now, now, uid))
    db.commit()
    return render_template("bowl.html",
                           bowl_cfg={"schedule": michigan_schedule()})


@app.route("/bowl/score", methods=["POST"])
@login_required
def bowl_score():
    """The game reports a finished game. Only ever raises a member's bests,
    so a replay can't cost them anything. Values are clamped to what the
    game can actually produce — this is a message board, not a bank, but
    nobody gets to post a 900-yard touchdown either."""
    d = request.get_json(silent=True) or {}

    def num(key, lo, hi):
        try:
            return max(lo, min(hi, int(d.get(key, 0))))
        except (TypeError, ValueError):
            return lo

    us, them = num("us", 0, 200), num("them", 0, 200)
    longest = num("longest", 0, 100)
    season_w, season_l = num("season_w", 0, 20), num("season_l", 0, 20)
    done = bool(d.get("season_done"))
    margin = us - them if us > them else 0

    db = get_db()
    uid = current_user()["id"]
    db.execute("INSERT OR IGNORE INTO bowl_scores (user_id, updated_at)"
               " VALUES (?, ?)", (uid, now_utc_iso()))
    row = db.execute("SELECT * FROM bowl_scores WHERE user_id = ?", (uid,)).fetchone()
    best_w, best_l = row["best_w"], row["best_l"]
    if done and (season_w > best_w or (season_w == best_w and season_l < best_l)):
        best_w, best_l = season_w, season_l
    db.execute(
        "UPDATE bowl_scores SET games = games + 1,"
        " wins = wins + ?, losses = losses + ?, seasons = seasons + ?,"
        " best_w = ?, best_l = ?,"
        " biggest_win = MAX(biggest_win, ?), longest_td = MAX(longest_td, ?),"
        " most_points = MAX(most_points, ?), updated_at = ?, last_at = ?"
        " WHERE user_id = ?",
        (1 if us > them else 0, 1 if us < them else 0, 1 if done else 0,
         best_w, best_l, margin, longest, us, now_utc_iso(), now_utc_iso(), uid))
    db.commit()
    return {"ok": True}


# ---------------------------------------------------------------- stadiums
# Guess where a college football stadium is. Five rounds, a photo each, you
# drop a pin on the lower 48 and score by how close you got.
#
# Every round is graded on the server. The browser is never told which
# stadium it is looking at until after the guess is in, and the game state
# lives in this process keyed by a random token — the answers are not in a
# cookie, where a curious member could read them straight out of the jar.
# Same single-worker assumption the chat and scoreboard caches already make.
STADIUM_GAMES = {}
STADIUM_LOCK = threading.Lock()
STADIUM_ROUNDS = 5
STADIUM_BULLSEYE = 25.0          # miles; close enough to call it a hit
PHOTO_DIR = DATA_DIR / "stadium_photos"


def stadium_photos():
    """Which stadiums we have a picture for: key -> {file, credit, ...}.

    Written by the admin fetch below and read on every round, so it is
    cached until the file changes.
    """
    idx = PHOTO_DIR / "index.json"
    try:
        stamp = idx.stat().st_mtime
    except OSError:
        return {}
    if PHOTO_CACHE.get("at") != stamp:
        try:
            PHOTO_CACHE["data"] = json.loads(idx.read_text())
            PHOTO_CACHE["at"] = stamp
        except (OSError, ValueError):
            return PHOTO_CACHE.get("data") or {}
    return PHOTO_CACHE.get("data") or {}


PHOTO_CACHE = {"at": None, "data": {}}


def stadium_key(s):
    return s["team"].lower().replace(" ", "-").replace("(", "").replace(")", "")


def haversine_miles(lat1, lon1, lat2, lon2):
    p = math.pi / 180
    h = (math.sin((lat2 - lat1) * p / 2) ** 2
         + math.cos(lat1 * p) * math.cos(lat2 * p)
         * math.sin((lon2 - lon1) * p / 2) ** 2)
    return 7917.5 * math.asin(min(1.0, math.sqrt(h)))


def stadium_points(miles):
    """5000 for a bullseye, falling away fast. Tuned for a country-sized
    map: 100 miles still scores well, 600 miles barely registers."""
    return int(round(5000 * math.exp(-miles / 250.0)))


WIKI_API = "https://en.wikipedia.org/w/api.php"
COMMONS_API = "https://commons.wikimedia.org/w/api.php"
# Wikimedia's User-Agent policy asks callers to identify themselves AND give
# a way to be contacted; requests without one get refused, which is what a
# datacentre IP like ours runs into first. The board's public address does
# that job — the admin's personal email is not theirs to have.
# The board's own address. CANONICAL_HOST (victorsboard.com) makes it the
# address in every link the board hands out and sends any other host there;
# unset, the Render address stays home and nothing redirects.
CANONICAL_HOST = (os.environ.get("CANONICAL_HOST") or "").strip().lower().rstrip("/")
SITE_URL = ("https://%s/" % CANONICAL_HOST) if CANONICAL_HOST else "https://the-victors-board.onrender.com/"
WIKI_UA = "TheVictorsBoard/1.0 (%s) python-requests" % SITE_URL


@app.before_request
def _come_home():
    """Any other host (the old Render address, www) goes to the canonical
    one, path and query intact. The MCP endpoint answers on every host,
    since a client told the old address would not follow a redirect on a
    POST; so do static files and uploads, which old pages still reference."""
    if not CANONICAL_HOST:
        return None
    host = (request.host or "").split(":")[0].lower()
    if host == CANONICAL_HOST or host in ("localhost", "127.0.0.1"):
        return None
    if request.path.startswith(("/mcp", "/static/", "/uploads/", "/healthz")):
        return None
    return redirect("https://" + CANONICAL_HOST + request.full_path.rstrip("?"), 301)
WIKI_REST = "https://en.wikipedia.org/api/rest_v1/page/summary/"
WIKI_GAP = 1.1          # seconds between calls; their limiter is not a suggestion
WIKI_TITLES = 40        # titles per query — the API takes up to 50
_wiki_last = [0.0]


class Throttled(Exception):
    """Wikimedia said no. Carries how long they asked us to wait."""

    def __init__(self, status, retry_after=None):
        self.status, self.retry_after = status, retry_after
        if retry_after:
            msg = ("Wikimedia is refusing us (HTTP %d) and asks for %s seconds."
                   % (status, int(retry_after)))
        else:
            msg = "Wikimedia is refusing us (HTTP %d)." % status
        Exception.__init__(self, msg + " Try again in a few minutes.")


def _wiki_get(url, params=None, tries=3):
    """One paced, retrying call."""
    import requests
    status, retry_after = 0, None
    for attempt in range(tries):
        wait = WIKI_GAP - (time.time() - _wiki_last[0])
        if wait > 0:
            time.sleep(wait)
        _wiki_last[0] = time.time()
        r = requests.get(url, params=params, timeout=15,
                         headers={"User-Agent": WIKI_UA,
                                  "Accept": "application/json",
                                  "Accept-Encoding": "gzip"})
        if r.status_code == 429 or r.status_code >= 500:
            status = r.status_code
            try:
                retry_after = float(r.headers.get("Retry-After") or 0) or None
            except ValueError:
                retry_after = None
            # If they have asked us to wait minutes, sitting here retrying
            # only burns the budget the fallback needs. Give up quickly.
            if retry_after and retry_after > 5:
                break
            if attempt == tries - 1:
                break
            time.sleep(min(retry_after or (1.5 * (attempt + 1)), 4.0))
            continue
        r.raise_for_status()
        return r.json()
    raise Throttled(status, retry_after)


def _rest_lead_image(title):
    """The CDN-backed summary endpoint, used when the query API turns us away.

    It is cached at the edge and far more tolerant than the action API, but
    it answers one title at a time and says nothing about licensing — so it
    is a way to find the picture, never a way to skip crediting it.
    """
    from urllib.parse import quote
    data = _wiki_get(WIKI_REST + quote(title.replace(" ", "_"), safe=""))
    src = ((data.get("originalimage") or {}).get("source")
           or (data.get("thumbnail") or {}).get("source") or "")
    if not src:
        return None
    name = src.rsplit("/", 1)[-1]
    if "/thumb/" in src:                     # .../thumb/a/ab/Name.jpg/800px-Name.jpg
        name = src.split("/thumb/", 1)[1].split("/")[2]
    from urllib.parse import unquote
    co = data.get("coordinates") or {}
    return (unquote(name), data.get("title") or title,
            co.get("lat"), co.get("lon"))


def _resolved(data):
    """MediaWiki rewrites the titles you asked for. Map ours to theirs."""
    q = data.get("query") or {}
    hop = {}
    for key in ("normalized", "redirects"):
        for h in q.get(key) or []:
            hop[h.get("from")] = h.get("to")
    pages = {p.get("title"): p for p in q.get("pages") or []}

    def find(title):
        seen = set()
        while title and title not in seen:
            if title in pages:
                return pages[title]
            seen.add(title)
            title = hop.get(title)
        return None
    return find


STADIUM_NEAR = 25.0     # miles an article may sit from the stadium we mean


def _lead_images(titles):
    """{requested title: (file, article title, lat, lon)} for a whole batch.

    Coordinates come back in the same call and cost nothing extra. They are
    what tells Memorial Stadium in Champaign from Memorial Stadium in
    Lincoln — four schools use that name and a search will happily hand you
    the wrong one.
    """
    out = {}
    for i in range(0, len(titles), WIKI_TITLES):
        chunk = titles[i:i + WIKI_TITLES]
        data = _wiki_get(WIKI_API, {"action": "query", "format": "json",
                                    "formatversion": "2",
                                    "prop": "pageimages|coordinates",
                                    "piprop": "name", "redirects": "1",
                                    "colimit": "max",
                                    "titles": "|".join(chunk)})
        find = _resolved(data)
        for t in chunk:
            page = find(t)
            if not page or not page.get("pageimage"):
                continue
            co = (page.get("coordinates") or [{}])[0]
            out[t] = (page["pageimage"], page.get("title") or t,
                      co.get("lat"), co.get("lon"))
    return out


def _article_fits(hit, s, need_coords):
    """Is this article really about this stadium? Ask the map, not the name."""
    lat, lon = hit[2], hit[3]
    if lat is None or lon is None:
        return not need_coords      # an exact name match can stand alone
    return haversine_miles(lat, lon, s["lat"], s["lon"]) <= STADIUM_NEAR


def _commons_info(names, width=1400):
    """{file name: {url, credit, licence, ...}} for a whole batch in one call."""
    out = {}
    for i in range(0, len(names), WIKI_TITLES):
        chunk = names[i:i + WIKI_TITLES]
        data = _wiki_get(COMMONS_API, {
            "action": "query", "format": "json", "formatversion": "2",
            "prop": "imageinfo", "iiprop": "url|extmetadata|mime",
            "iiurlwidth": str(width),
            "titles": "|".join("File:" + n for n in chunk)})
        find = _resolved(data)
        for n in chunk:
            page = find("File:" + n)
            for info in (page or {}).get("imageinfo") or []:
                meta = info.get("extmetadata") or {}

                def m(key):
                    v = (meta.get(key) or {}).get("value") or ""
                    return re.sub(r"<[^>]+>", " ", v).strip()

                out[n] = {"url": info.get("thumburl") or info.get("url"),
                          "mime": info.get("mime") or "",
                          "credit": re.sub(r"\s+", " ",
                                           m("Artist") or m("Credit")
                                           or "Wikimedia Commons"),
                          "license": m("LicenseShortName") or m("License"),
                          "source": info.get("descriptionurl") or ""}
    return out


def _keep_photo(url):
    """Download one picture and keep our own downscaled copy."""
    import requests
    from PIL import Image
    r = requests.get(url, timeout=20, headers={"User-Agent": WIKI_UA})
    r.raise_for_status()
    PHOTO_DIR.mkdir(parents=True, exist_ok=True)
    fn = secrets.token_hex(16) + ".jpg"
    path = PHOTO_DIR / fn
    path.write_bytes(r.content)
    with IMG_WORK:                  # same memory guard the uploader uses
        img = Image.open(path)
        img.draft("RGB", (2400, 2400))
        img.thumbnail((1400, 1400))
        img.convert("RGB").save(path, "JPEG", quality=82)
    return fn


def fetch_stadium_photos(wanted, budget=20.0):
    """Find pictures for a batch of stadiums.

    Two API calls cover the whole batch instead of six per stadium, which is
    what tripped Wikimedia's rate limiter. Stops when the time budget is
    spent — a single worker serves this whole board, and a request that runs
    past gunicorn's timeout takes the board down with it.

    Returns (found, failures, done) where done is how many of `wanted` were
    actually looked at.
    """
    started = time.time()
    found, failures = {}, []
    if not wanted:
        return found, failures, 0

    # leads are keyed by TEAM, never by stadium name: four schools call
    # their ground Memorial Stadium, and keying by name had all four of them
    # sharing one slot and overwriting each other.
    titles = sorted({s["stadium"] for s in wanted})
    try:
        by_title = _lead_images(titles)
    except Throttled as exc:
        # the batch query is barred; the CDN summary endpoint usually is not
        by_title = {}
        for t in titles:
            if time.time() - started > budget * 0.6:
                break
            try:
                hit = _rest_lead_image(t)
            except Throttled:
                return found, ["%s" % exc], 0     # both doors shut; say so once
            except Exception:
                continue
            if hit:
                by_title[t] = hit
        if not by_title:
            return found, ["%s" % exc], 0
    except Exception as exc:
        return found, ["%s" % exc], 0

    # An exact-title hit still has to be in the right place: "Memorial
    # Stadium" may well resolve to somebody else's Memorial Stadium.
    leads = {}
    for s in wanted:
        hit = by_title.get(s["stadium"])
        if hit and _article_fits(hit, s, False):
            leads[stadium_key(s)] = hit

    # anything unresolved gets a search, and several candidates to choose from
    misses = [s for s in wanted if stadium_key(s) not in leads]
    candidates = {}
    for s in misses:
        if time.time() - started > budget * 0.5:
            break
        query = "%s %s %s football stadium" % (s["stadium"], s["team"], s["city"])
        try:
            sr = _wiki_get(WIKI_API, {"action": "query", "format": "json",
                                      "formatversion": "2", "list": "search",
                                      "srsearch": query, "srlimit": "5"})
            hits = [h["title"] for h in (sr.get("query") or {}).get("search") or []]
            if hits:
                candidates[stadium_key(s)] = hits
            else:
                failures.append("%s (%s) - no article found"
                                % (s["stadium"], s["team"]))
        except Throttled:
            break                     # stop asking; the rest wait for later
        except Exception as exc:
            failures.append("%s (%s) - %s" % (s["stadium"], s["team"], exc))

    if candidates:
        every = sorted({t for hits in candidates.values() for t in hits})
        try:
            looked = _lead_images(every)
        except Exception:
            looked = {}
        for s in misses:
            hits = candidates.get(stadium_key(s)) or []
            # the nearest article that is actually near the stadium, rather
            # than whatever the search engine put at the top
            best, bestd = None, STADIUM_NEAR
            for t in hits:
                hit = looked.get(t)
                if not hit or hit[2] is None:
                    continue
                d = haversine_miles(hit[2], hit[3], s["lat"], s["lon"])
                if d <= bestd:
                    best, bestd = hit, d
            if best:
                leads[stadium_key(s)] = best
            elif hits:
                failures.append("%s (%s) - no article found near %s, %s"
                                % (s["stadium"], s["team"], s["city"], s["state"]))

    try:
        info = _commons_info(sorted({v[0] for v in leads.values()}))
    except Exception as exc:
        return found, failures + ["%s" % exc], 0

    done = 0
    for s in wanted:
        if stadium_key(s) not in leads:
            done += 1
            continue
        if time.time() - started > budget:
            break                     # the rest wait for the next click
        done += 1
        name, article, alat, alon = leads[stadium_key(s)]
        meta = info.get(name)
        if not meta or not meta.get("url"):
            failures.append("%s — %s is not on Commons" % (s["stadium"], name))
            continue
        if meta["mime"] and not meta["mime"].startswith("image/"):
            failures.append("%s — %s is not an image (%s)"
                            % (s["stadium"], name, meta["mime"]))
            continue
        try:
            fn = _keep_photo(meta["url"])
        except Exception as exc:
            failures.append("%s — download failed: %s" % (s["stadium"], exc))
            continue
        found[stadium_key(s)] = {
            "file": fn, "credit": meta["credit"][:160],
            "license": meta["license"][:60], "source": meta["source"],
            "wiki": article, "commons_file": name,
            "team": s["team"], "stadium": s["stadium"],
            "miles_off": (round(haversine_miles(alat, alon, s["lat"], s["lon"]), 1)
                          if alat is not None else None)}
    return found, failures, done


def recheck_stadium_photos(budget=20.0):
    """Verify what's already on the shelf against the map.

    Anything fetched before the coordinate check went in was matched on
    name alone, which is how Illinois and Indiana both ended up with
    Nebraska's Memorial Stadium. Ask each stored article where it is and
    drop the ones that are somewhere else.
    """
    started = time.time()
    have = stadium_photos()
    by_key = {stadium_key(s): s for s in load_stadiums()}
    todo = [(k, v) for k, v in have.items()
            if v.get("miles_off") is None and v.get("wiki") and k in by_key]
    if not todo:
        return 0, 0, len(have)
    titles = sorted({v["wiki"] for _, v in todo})[:WIKI_TITLES]
    try:
        looked = _lead_images(titles)
    except Exception:
        return 0, 0, len(have)
    checked = dropped = 0
    keep = {}
    for key, entry in todo:
        if time.time() - started > budget:
            break
        hit = looked.get(entry["wiki"])
        if not hit or hit[2] is None:
            continue                  # no coordinates to judge it by
        s = by_key[key]
        miles = haversine_miles(hit[2], hit[3], s["lat"], s["lon"])
        checked += 1
        if miles > STADIUM_NEAR:
            drop_stadium_photo(key)
            dropped += 1
        else:
            keep[key] = dict(entry, miles_off=round(miles, 1))
    if keep:
        save_stadium_photos(keep)
    return checked, dropped, len(stadium_photos())


def save_stadium_photos(found):
    """Merge new entries into the index on disk, under the lock."""
    with STADIUM_LOCK:
        PHOTO_DIR.mkdir(parents=True, exist_ok=True)
        idx_path = PHOTO_DIR / "index.json"
        try:
            idx = json.loads(idx_path.read_text())
        except (OSError, ValueError):
            idx = {}
        idx.update(found)
        idx_path.write_text(json.dumps(idx, indent=1, sort_keys=True))
    PHOTO_CACHE["at"] = None
    return len(idx)


def drop_stadium_photo(key):
    with STADIUM_LOCK:
        idx_path = PHOTO_DIR / "index.json"
        try:
            idx = json.loads(idx_path.read_text())
        except (OSError, ValueError):
            return False
        entry = idx.pop(key, None)
        if entry is None:
            return False
        idx_path.write_text(json.dumps(idx, indent=1, sort_keys=True))
        try:
            (PHOTO_DIR / entry["file"]).unlink(missing_ok=True)
        except OSError:
            pass
    PHOTO_CACHE["at"] = None
    return True


def _prune_stadium_games():
    cutoff = time.time() - 7200
    for tok in [t for t, g in STADIUM_GAMES.items() if g["at"] < cutoff]:
        STADIUM_GAMES.pop(tok, None)


BOWL_LOCK = threading.Lock()


def _bowl_month_key():
    day = datetime.now(timezone.utc).astimezone(BOARD_TZ)
    return "bowl_msg_" + day.strftime("%Y-%m")


def seed_bowl_standings(db):
    """Once a calendar month, Skeeps posts the Victard Bowl standings to
    Scores. A season is twelve games, so waiting for somebody to finish one
    would leave the board silent about the thing for weeks. As soon as
    anyone has played, he posts the career table and switches to ranking by
    best season once there is a finished one to rank."""
    with BOWL_LOCK:
        key = _bowl_month_key()
        if get_setting(key):
            return None
        rows = db.execute(
            "SELECT b.*, u.handle FROM bowl_scores b JOIN users u ON u.id = b.user_id"
            " WHERE b.games > 0"
            " ORDER BY b.best_w DESC, b.best_l ASC, b.wins DESC, b.games ASC"
            " LIMIT 10").fetchall()
        if not rows:
            return None
        uid = board_user_id(db)
        if uid is None:
            return None
        # with no finished seasons the best_w/best_l keys are all zero, so
        # the same ordering already falls through to career record
        anyone_done = any(r["seasons"] for r in rows)
        month = datetime.now(timezone.utc).astimezone(BOARD_TZ).strftime("%B")
        lines = []
        for i, r in enumerate(rows, 1):
            crown = " \U0001F3C6" if r["seasons"] and r["best_l"] == 0 else ""
            if anyone_done:
                best = ("%d-%d" % (r["best_w"], r["best_l"]) if r["seasons"]
                        else "still playing one")
                tail = "best season %s · career %d-%d" % (best, r["wins"], r["losses"])
            else:
                tail = "%d-%d in %d game%s" % (r["wins"], r["losses"], r["games"],
                                               "" if r["games"] == 1 else "s")
            lines.append("%d. <b>%s</b>%s — %s · longest %d yds"
                         % (i, r["handle"], crown, tail, r["longest_td"]))
        unbeaten = [r["handle"] for r in rows if r["seasons"] and r["best_l"] == 0]
        body = ("Victard Bowl standings for %s, ranked by %s.\n\n%s"
                % (month,
                   "best finished season" if anyone_done
                   else "record so far — nobody has finished a season yet",
                   "\n".join(lines)))
        if unbeaten:
            body += ("\n\nUndefeated, and therefore above suspicion: <b>%s</b>."
                     % ", ".join(unbeaten))
        body += ('\n\n<a href="/bowl/leaderboard">Full leaderboard</a> · '
                 '<a href="/bowl">Play a game</a>')
        cur = db.execute(
            "INSERT INTO messages (thread_id, parent_id, subject, body,"
            " author_name, user_id, created_at, board)"
            " VALUES (NULL, NULL, ?, ?, 'Skeeps', ?, ?, 'scores')",
            ("\U0001F3C8 Victard Bowl standings — %s*" % month, body, uid,
             now_utc_iso()))
        mid = cur.lastrowid
        db.execute("UPDATE messages SET thread_id = ? WHERE id = ?", (mid, mid))
        db.commit()
        set_setting(key, str(mid))
        return mid


@app.route("/bowl/leaderboard")
@login_required
def bowl_leaderboard():
    rows = get_db().execute(
        "SELECT b.*, u.handle FROM bowl_scores b JOIN users u ON u.id = b.user_id"
        " WHERE b.games > 0"
        " ORDER BY b.best_w DESC, b.best_l ASC, b.wins DESC, b.games ASC").fetchall()
    return render_template("bowl_leaderboard.html", rows=rows)


@app.route("/settings")
def settings():
    # Every control here is a per-device browser preference (theme, text
    # size) stored in localStorage — no account, no server state. Works
    # for guests, and inside the Android/iOS home-screen install where
    # there's no browser chrome to lean on.
    return render_template("settings.html",
                           admin_email=ADMIN_EMAIL,
                           builder_email=BUILDER_EMAIL)


@app.route("/pervert")
def pervert():
    return render_template("pervert.html")


@app.route("/stats")
def stats():
    db = get_db()
    total = db.execute("SELECT COUNT(*) c FROM messages").fetchone()["c"]
    members = db.execute("SELECT COUNT(*) c FROM users").fetchone()["c"]
    top_posters = db.execute(
        "SELECT author_name, COUNT(*) c FROM messages"
        " GROUP BY author_name ORDER BY c DESC, author_name LIMIT 20").fetchall()
    top_threads = db.execute(
        "SELECT m.id, m.subject, m.author_name, COUNT(r.id) replies"
        " FROM messages m JOIN messages r ON r.thread_id = m.id AND r.id != m.id"
        " WHERE m.parent_id IS NULL GROUP BY m.id"
        " ORDER BY replies DESC LIMIT 10").fetchall()

    # rush hour and the busiest day both need board-timezone dates, so both
    # come out of the one pass over the posts
    hour_counts = [0] * 24
    day_counts = {}
    for row in db.execute("SELECT created_at FROM messages"):
        try:
            dt = datetime.fromisoformat(row["created_at"])
        except ValueError:
            continue
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        local = dt.astimezone(BOARD_TZ)
        hour_counts[local.hour] += 1
        key = local.strftime("%Y-%m-%d")
        day_counts[key] = day_counts.get(key, 0) + 1
    rush_hour = max(range(24), key=lambda h: hour_counts[h]) if total else 0
    rush_label = datetime(2000, 1, 1, rush_hour).strftime("%I %p").lstrip("0")

    # the busiest day the board has ever had, by posts. Goes back further
    # than the traffic counters do — those only started when they were built
    busiest = None
    if day_counts:
        day, count = max(day_counts.items(), key=lambda kv: (kv[1], kv[0]))
        when = datetime.strptime(day, "%Y-%m-%d")
        busiest = {"day": day, "posts": count,
                   "label": when.strftime("%A, %B %-d, %Y").replace(" 0", " ")}

    # and the busiest by people through the door
    peak = db.execute(
        "SELECT day, uniques, pageviews FROM traffic"
        " ORDER BY pageviews DESC, day DESC LIMIT 1").fetchone()
    peak_label = None
    if peak:
        try:
            peak_label = datetime.strptime(peak["day"], "%Y-%m-%d").strftime(
                "%A, %B %-d, %Y").replace(" 0", " ")
        except ValueError:
            peak_label = peak["day"]

    traffic_days = db.execute(
        "SELECT * FROM traffic ORDER BY day DESC LIMIT 14").fetchall()
    month_prefix = datetime.now(timezone.utc).astimezone(BOARD_TZ).strftime("%Y-%m")
    month = db.execute(
        "SELECT COALESCE(SUM(pageviews), 0) pv, COALESCE(SUM(uniques), 0) uv"
        " FROM traffic WHERE day LIKE ?", (month_prefix + "%",)).fetchone()
    return render_template("stats.html", total=total, members=members,
                           top_posters=top_posters, top_threads=top_threads,
                           rush_label=rush_label, rush_count=hour_counts[rush_hour],
                           busiest=busiest, peak=peak, peak_label=peak_label,
                           traffic_days=traffic_days, month=month,
                           month_name=datetime.now(timezone.utc)
                               .astimezone(BOARD_TZ).strftime("%B"),
                           changelog_count=len(CHANGELOG))


@app.route("/stats/log")
def changelog():
    return render_template("changelog.html", days=changelog_days(),
                           count=len(CHANGELOG))


# The running log: one line per change to the board, newest first, from
# tools/changelog.py (the server can't read git itself). Voltron Blue asked
# for it — "I'd check in on a running log if it were published."
def _load_changelog():
    try:
        return json.loads((APP_DIR / "changelog.json").read_text())
    except (OSError, ValueError):
        return []


CHANGELOG = _load_changelog()


def changelog_days():
    """[(day, [what, ...]), ...] newest day first, in commit order within."""
    days, order = {}, []
    for e in CHANGELOG:
        if e["day"] not in days:
            days[e["day"]] = []
            order.append(e["day"])
        days[e["day"]].append(e["what"])
    return [(d, days[d]) for d in order]


@app.route("/rss.xml")
def rss():
    from xml.sax.saxutils import escape as xesc
    rows = get_db().execute(
        "SELECT * FROM messages WHERE COALESCE(chat_only, 0) = 0"
        " ORDER BY id DESC LIMIT 50").fetchall()
    root_url = request.url_root.rstrip("/")
    items = []
    for r in rows:
        link = root_url + url_for("message", message_id=r["id"])
        try:
            pub = datetime.fromisoformat(r["created_at"]).strftime(
                "%a, %d %b %Y %H:%M:%S +0000")
        except ValueError:
            pub = ""
        label = BOARD_LABELS.get(r["board"])
        title = (f"[{label}] " if label else "") + r["subject"]
        desc = f"By {r['author_name']}."
        if r["body"]:
            desc += " " + render_post(r["body"], tagged=False)   # no affiliate tags in a feed
        items.append(
            f"<item><title>{xesc(title)}</title><link>{xesc(link)}</link>"
            f"<guid>{xesc(link)}</guid><pubDate>{pub}</pubDate>"
            f"<description>{xesc(desc)}</description></item>")
    xml = ('<?xml version="1.0" encoding="UTF-8"?>'
           '<rss version="2.0"><channel>'
           f"<title>{xesc(get_setting('site_title'))}</title>"
           f"<link>{xesc(root_url)}</link>"
           "<description>Latest posts</description>"
           + "".join(items) + "</channel></rss>")
    return app.response_class(xml, mimetype="application/rss+xml")


@app.route("/edit/<int:message_id>", methods=["GET", "POST"])
@login_required
def edit(message_id):
    db = get_db()
    msg = db.execute("SELECT * FROM messages WHERE id = ?", (message_id,)).fetchone()
    if msg is None:
        abort(404)
    user = current_user()
    if msg["user_id"] != user["id"] and not user["is_admin"]:
        abort(403)
    if request.method == "POST":
        subject = request.form.get("subject", "").strip()
        body = resolve_gif_pages(resolve_reddit_links(request.form.get("body", "").strip()))
        subject, body = subject_only(subject, body)
        image_url = request.form.get("image_url", "").strip()
        if not subject:
            flash("A subject is required.")
        else:
            if image_url and not image_url.lower().startswith(
                    ("http://", "https://", "/uploads/")):
                image_url = ""
            uploaded = save_uploaded_images()
            if uploaded:
                image_url = uploaded[0]
                if len(uploaded) > 1:
                    root = request.url_root.rstrip("/")
                    extras = "\n".join(
                        u if u.startswith("http") else root + u
                        for u in uploaded[1:])
                    body = (body + "\n\n" + extras).strip()
            image_size = request.form.get("image_size")
            if image_size not in ("small", "medium", "large"):
                image_size = None
            db.execute(
                "UPDATE messages SET subject = ?, body = ?, image_url = ?,"
                " image_size = ?, edited_at = ? WHERE id = ?",
                (subject, body or None, image_url or None, image_size,
                 now_utc_iso(), message_id))
            db.commit()
            return redirect(url_for("message", message_id=message_id))
    return render_template("edit.html", msg=msg)


@app.route("/search")
def search():
    q = request.args.get("q", "").strip()
    by = request.args.get("by", "").strip()[:30]
    results = []
    if by:
        # everything one member wrote, newest first: the handle on a post
        # links here. Alias posts count too; they're theirs.
        results = get_db().execute(
            "SELECT * FROM messages WHERE author_name = ? COLLATE NOCASE" + hidden() +
            " ORDER BY created_at DESC, id DESC LIMIT 200", (by,)).fetchall()
    elif q:
        like = f"%{q}%"
        results = get_db().execute(
            "SELECT * FROM messages WHERE (subject LIKE ? OR body LIKE ? "
            "OR author_name LIKE ? OR alias LIKE ?)" + hidden() +
            " ORDER BY created_at DESC LIMIT 200",
            (like, like, like, like)).fetchall()
    return render_template("search.html", q=q, by=by, results=results)


# --------------------------------------------------------------------- auth

@app.route("/register", methods=["GET", "POST"])
def register():
    if get_setting("registration_open") != "1":
        return render_template("register.html", closed=True)
    if request.method == "POST":
        handle = request.form.get("handle", "").strip()
        password = request.form.get("password", "")
        db = get_db()
        if not re.fullmatch(HANDLE_RE, handle or ""):
            flash("Handle must be 2-30 characters (letters, numbers, basic punctuation).")
        elif len(password) < 6:
            flash("Password must be at least 6 characters.")
        elif db.execute("SELECT 1 FROM users WHERE handle = ?", (handle,)).fetchone():
            flash("That handle is taken.")
        else:
            first_user = db.execute("SELECT COUNT(*) c FROM users").fetchone()["c"] == 0
            cur = db.execute(
                "INSERT INTO users (handle, password_hash, is_admin, created_at)"
                " VALUES (?, ?, ?, ?)",
                (handle, generate_password_hash(password), int(first_user),
                 now_utc_iso()))
            db.commit()
            session.clear()
            session["user_id"] = cur.lastrowid
            session.permanent = True
            if first_user:
                flash("Welcome! As the first registered user you are an admin.")
            return redirect(url_for("index", board_name="main"))
    return render_template("register.html", closed=False)


# login rate limit: after LOGIN_MAX_FAILS failed tries from one address,
# that address waits out LOGIN_COOLDOWN before trying again
LOGIN_FAILS = {}          # ip -> [monotonic times of recent failures]
LOGIN_LOCK = threading.Lock()
IMG_WORK = threading.Semaphore(2)   # bound concurrent PIL decodes
LOGIN_MAX_FAILS = 5
LOGIN_WINDOW = 900        # failures older than this stop counting
LOGIN_COOLDOWN = 900


def login_blocked(ip):
    now = time.monotonic()
    with LOGIN_LOCK:
        fails = [t for t in LOGIN_FAILS.get(ip, []) if now - t < LOGIN_WINDOW]
        LOGIN_FAILS[ip] = fails
        if len(LOGIN_FAILS) > 5000:   # bot-swarm memory backstop
            LOGIN_FAILS.clear()
        return len(fails) >= LOGIN_MAX_FAILS


def login_failed(ip):
    with LOGIN_LOCK:
        LOGIN_FAILS.setdefault(ip, []).append(time.monotonic())


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        if login_blocked(client_ip()):
            flash("Too many failed tries — wait 15 minutes and try again "
                  "(or email the admins for a password reset).")
            return render_template("login.html")
        handle = request.form.get("handle", "").strip()
        password = request.form.get("password", "")
        row = get_db().execute("SELECT * FROM users WHERE handle = ?", (handle,)).fetchone()
        if row and check_password_hash(row["password_hash"], password):
            if row["is_banned"]:
                flash("This account is banned.")
            else:
                session.clear()
                session["user_id"] = row["id"]
                if row["session_token"]:
                    session["token"] = row["session_token"]
                session.permanent = True
                target = request.args.get("next") or url_for("index", board_name="main")
                if not target.startswith("/"):
                    target = url_for("index", board_name="main")
                return redirect(target)
        else:
            login_failed(client_ip())
            flash("Wrong handle or password.")
    return render_template("login.html")


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("index", board_name="main"))


# -------------------------------------------------------------------- admin

def _admin_post(db):
    """The admin actions, shared by every admin subpage's form."""
    action = request.form.get("action")
    if action == "settings":
        set_setting("site_title", request.form.get("site_title", "The Victors"))
        set_setting("header_html", request.form.get("header_html", ""))
        set_setting("links_html", request.form.get("links_html", ""))
        set_setting("registration_open",
                    "1" if request.form.get("registration_open") else "0")
        threshold = request.form.get("hof_threshold", type=int)
        if threshold and 1 <= threshold <= 99:
            set_setting("hof_threshold", str(threshold))
        chat_min = request.form.get("chat_min_posts", type=int)
        if chat_min is not None and 0 <= chat_min <= 9999:
            set_setting("chat_min_posts", str(chat_min))
        chat_days = request.form.get("chat_min_days", type=int)
        if chat_days is not None and 0 <= chat_days <= 3650:
            set_setting("chat_min_days", str(chat_days))
        intro = request.form.get("chat_intro_id", "").strip()
        if intro == "" or intro.isdigit():
            set_setting("chat_intro_id", intro)
        set_setting("chat_lore", request.form.get("chat_lore", "").strip())
        set_setting("podcast_channel_id",
                    request.form.get("podcast_channel_id", "").strip())
        set_setting("podcast_title_filter",
                    request.form.get("podcast_title_filter", "").strip())
        when = request.form.get("countdown_at", "").strip()
        if when:
            try:
                datetime.fromisoformat(when)
            except ValueError:
                flash("That countdown date isn't a date I can read — try "
                      "2027-04-09, or leave it blank to take the clock down.")
                when = get_setting("countdown_at") or ""
        set_setting("countdown_at", when)
        set_setting("countdown_label",
                    request.form.get("countdown_label", "").strip())
        since = request.form.get("humiliation_at", "").strip()
        if since:
            try:
                datetime.fromisoformat(since)
            except ValueError:
                flash("That humiliation date isn't a date I can read — try "
                      "2026-11-14, or leave it blank to take the sign down.")
                since = get_setting("humiliation_at") or ""
        set_setting("humiliation_at", since)
        set_setting("humiliation_what",
                    request.form.get("humiliation_what", "").strip())
        flash("Settings saved.")
    elif action == "create_user":
        handle = request.form.get("handle", "").strip()
        if not re.fullmatch(HANDLE_RE, handle or ""):
            flash("Handle must be 2-30 characters (letters, numbers, basic punctuation).")
        elif db.execute("SELECT 1 FROM users WHERE handle = ?", (handle,)).fetchone():
            flash("That handle is taken.")
        else:
            new_pw = secrets.token_urlsafe(8)
            db.execute(
                "INSERT INTO users (handle, password_hash, created_at) VALUES (?, ?, ?)",
                (handle, generate_password_hash(new_pw),
                 now_utc_iso()))
            db.commit()
            flash(f"Created {handle} with password: {new_pw} "
                  f"(share it with them privately; they can keep it or you can "
                  f"reset it later)")
    elif action == "delete_user":
        uid = request.form.get("user_id", type=int)
        target = db.execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone()
        if target is None:
            flash("No such user.")
        elif target["is_admin"]:
            flash("Admins can't be deleted.")
        else:
            # posts keep their author name; the handle becomes free again
            db.execute("UPDATE messages SET user_id = NULL WHERE user_id = ?", (uid,))
            db.execute("DELETE FROM message_reads WHERE user_id = ?", (uid,))
            db.execute("DELETE FROM users WHERE id = ?", (uid,))
            db.commit()
            flash(f"Deleted account {target['handle']} (their posts remain, "
                  f"the handle is free to register again).")
    elif action == "rename":
        uid = request.form.get("user_id", type=int)
        new = request.form.get("new_handle", "").strip()
        target = db.execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone()
        if target is None:
            flash("No such user.")
        elif not re.fullmatch(HANDLE_RE, new):
            flash("Handle must be 2-30 characters (letters, numbers, "
                  "basic punctuation).")
        elif db.execute("SELECT 1 FROM users WHERE handle = ? AND id != ?",
                        (new, uid)).fetchone():
            flash("That handle is taken.")
        elif new == target["handle"]:
            flash("That's already their handle.")
        else:
            db.execute("UPDATE users SET handle = ? WHERE id = ?", (new, uid))
            # their posts carry the handle denormalized — bring history along
            db.execute("UPDATE messages SET author_name = ? WHERE user_id = ?",
                       (new, uid))
            db.commit()
            flash(f"Renamed {target['handle']} to {new} — all their posts "
                  f"now show the new handle; password and login unchanged.")
    elif action == "block_ip":
        ip = clean_ip(request.form.get("ip"))
        if ip is None:
            flash("That isn't an IP address.")
        elif ip == clean_ip(client_ip()):
            flash("That's the address you're on right now. Not blocking it.")
        else:
            db.execute("INSERT OR REPLACE INTO blocked_ips (ip, note, created_at) VALUES (?, ?, ?)",
                       (ip, (request.form.get("note") or "").strip()[:100], now_utc_iso()))
            db.commit()
            blocked_ips(fresh=True)
            flash(f"Blocked {ip}.")
    elif action == "unblock_ip":
        db.execute("DELETE FROM blocked_ips WHERE ip = ?", (request.form.get("ip") or "",))
        db.commit()
        blocked_ips(fresh=True)
        flash(f"Unblocked {request.form.get('ip')}.")
    elif action == "block_member":
        # ban the account and shut out every address it has posted from
        uid = request.form.get("user_id", type=int)
        target = db.execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone()
        if target is None or target["is_admin"]:
            flash("No such member, or an admin.")
        else:
            mine = clean_ip(client_ip())
            ips = sorted({clean_ip(r[0]) for r in db.execute(
                "SELECT DISTINCT ip_address FROM messages WHERE user_id = ? AND ip_address IS NOT NULL",
                (uid,))} - {None, mine})
            shared = [ip for ip in ips if db.execute(
                "SELECT 1 FROM messages WHERE ip_address = ? AND user_id != ? LIMIT 1", (ip, uid)).fetchone()]
            db.execute("UPDATE users SET is_banned = 1 WHERE id = ?", (uid,))
            for ip in ips:
                db.execute("INSERT OR REPLACE INTO blocked_ips (ip, note, created_at) VALUES (?, ?, ?)",
                           (ip, target["handle"], now_utc_iso()))
            db.commit()
            blocked_ips(fresh=True)
            msg = f"Banned {target['handle']} and blocked {len(ips)} address{'' if len(ips) == 1 else 'es'}."
            if not ips:
                msg += " They have no posts with an address on record."
            if shared:
                msg += (f" {len(shared)} of them {'was' if len(shared) == 1 else 'were'} also used by other"
                        " members, who are now blocked too: check the list below.")
            flash(msg)
    elif action in ("ban", "unban", "make_admin", "reset_password", "chat_in", "chat_out"):
        uid = request.form.get("user_id", type=int)
        target = db.execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone()
        if target is None:
            flash("No such user.")
        elif action in ("chat_in", "chat_out"):
            db.execute("UPDATE users SET chat_ok = ? WHERE id = ?",
                       (1 if action == "chat_in" else 0, uid))
            db.commit()
            flash(f"{target['handle']} is {'in' if action == 'chat_in' else 'out of'} the chat.")
        elif action == "ban":
            db.execute("UPDATE users SET is_banned = 1 WHERE id = ?", (uid,))
            db.commit()
            flash(f"Banned {target['handle']}.")
        elif action == "unban":
            db.execute("UPDATE users SET is_banned = 0 WHERE id = ?", (uid,))
            db.commit()
            flash(f"Unbanned {target['handle']}.")
        elif action == "make_admin":
            db.execute("UPDATE users SET is_admin = 1 WHERE id = ?", (uid,))
            db.commit()
            flash(f"{target['handle']} is now an admin.")
        elif action == "reset_password":
            new_pw = secrets.token_urlsafe(8)
            # rotating the session token logs the user out everywhere
            db.execute("UPDATE users SET password_hash = ?, session_token = ?"
                       " WHERE id = ?",
                       (generate_password_hash(new_pw), secrets.token_hex(16), uid))
            db.commit()
            flash(f"New password for {target['handle']}: {new_pw} "
                  f"(share it with them privately). Their existing logins "
                  f"were signed out.")

def _admin_nav():
    return [("admin", "Overview"), ("admin_settings", "Settings"),
            ("admin_users", "Members"), ("admin_intros", "Intros"),
            ("admin_pickem", "Pick 'em"), ("admin_games", "Games"),
            ("admin_backups", "Backups")]


def intro_thread(db):
    """The intro megathread's root row, or None when none is set."""
    raw = get_setting("chat_intro_id") or ""
    if not raw.isdigit():
        return None
    return db.execute("SELECT * FROM messages WHERE id = ? AND parent_id IS NULL",
                      (int(raw),)).fetchone()


def fold_thread(db, root, mega):
    """A whole thread becomes a reply in the megathread: the root hangs
    under it, the root's replies stay under the root. Nothing is lost and
    every address still works."""
    if root["parent_id"] is not None or root["id"] == mega["id"] or root["thread_id"] == mega["id"]:
        return False
    db.execute("UPDATE messages SET thread_id = ? WHERE thread_id = ?", (mega["id"], root["id"]))
    db.execute("UPDATE messages SET parent_id = ?, board = ?, pinned = 0 WHERE id = ?",
               (mega["id"], mega["board"], root["id"]))
    db.commit()
    return True


@app.route("/admin/crosspost/<int:message_id>", methods=["POST"])
@admin_required
def crosspost_message(message_id):
    """One click sends a post to the other board as a new topic there, under
    the account the environment names. The topic's address is kept on the
    post so it can't go twice."""
    db = get_db()
    msg = db.execute("SELECT * FROM messages WHERE id = ?", (message_id,)).fetchone()
    if msg is None:
        abort(404)
    if not crosspost.enabled():
        flash("Cross-posting isn't set up: the %s address and key aren't in the environment." % crosspost.NAME)
    elif msg["crosspost_url"]:
        flash("That one is already on %s." % crosspost.NAME)
    else:
        source = SITE_URL.rstrip("/") + url_for("message", message_id=message_id)
        try:
            where = crosspost.send(msg, source)
        except Exception as e:
            flash("Didn't go: %s" % e)
        else:
            db.execute("UPDATE messages SET crosspost_url = ? WHERE id = ?", (where, message_id))
            db.commit()
            flash("On %s." % crosspost.NAME, "success")
    return redirect(url_for("message", message_id=message_id))


@app.route("/admin/fold/<int:message_id>", methods=["POST"])
@admin_required
def fold_message(message_id):
    db = get_db()
    msg = db.execute("SELECT * FROM messages WHERE id = ?", (message_id,)).fetchone()
    if msg is None:
        abort(404)
    root = db.execute("SELECT * FROM messages WHERE id = ?", (msg["thread_id"],)).fetchone()
    mega = intro_thread(db)
    if mega is None:
        flash("No intro thread is set. Admin settings, Intro thread.")
    elif fold_thread(db, root, mega):
        flash("Folded into the intro thread.")
    else:
        flash("That one can't be folded: it's the intro thread, or already in it.")
    return redirect(url_for("message", message_id=message_id))


@app.route("/admin/intros", methods=["GET", "POST"])
@admin_required
def admin_intros():
    """The sweep: threads from the last two weeks whose subject reads like
    an introduction, folded into the intro thread in one go. Each is a
    checkbox, all ticked; untick the false matches."""
    db = get_db()
    mega = intro_thread(db)
    if request.method == "POST":
        n = 0
        if mega is not None:
            for raw in request.form.getlist("thread_id"):
                if raw.isdigit():
                    root = db.execute("SELECT * FROM messages WHERE id = ?", (int(raw),)).fetchone()
                    if root is not None and fold_thread(db, root, mega):
                        n += 1
        flash("Folded %d thread%s into the intro thread." % (n, "" if n == 1 else "s"))
        return redirect(url_for("admin_intros"))
    candidates = []
    if mega is not None:
        cutoff = (datetime.now(timezone.utc) - timedelta(days=14)).replace(tzinfo=None).isoformat(timespec="seconds")
        candidates = [r for r in db.execute(
            "SELECT m.id, m.subject, m.author_name, m.created_at,"
            " (SELECT COUNT(*) FROM messages r WHERE r.thread_id = m.id AND r.id != m.id) replies"
            " FROM messages m WHERE m.parent_id IS NULL AND m.id != ? AND m.created_at >= ?"
            " ORDER BY m.created_at DESC", (mega["id"], cutoff)) if INTRO_RE.search(r["subject"] or "")]
    return render_template("admin_intros.html", admin_nav=_admin_nav(), mega=mega, candidates=candidates)


@app.route("/admin")
@admin_required
def admin():
    db = get_db()
    counts = db.execute("SELECT COUNT(*) total FROM messages").fetchone()
    # humans only: the reserved Skeeps account (hash '!') isn't a member
    members = db.execute("SELECT COUNT(*) c FROM users"
                         " WHERE password_hash != '!'").fetchone()["c"]
    upload_files = [p for p in UPLOAD_DIR.glob("*") if p.is_file()]
    disk = {
        "db_mb": round(DB_PATH.stat().st_size / 1e6, 1) if DB_PATH.exists() else 0,
        "uploads_mb": round(sum(p.stat().st_size for p in upload_files) / 1e6, 1),
        "upload_count": len(upload_files),
    }
    return render_template("admin.html", admin_nav=_admin_nav(),
                           counts=counts, members=members, disk=disk)


@app.route("/admin/settings", methods=["GET", "POST"])
@admin_required
def admin_settings():
    db = get_db()
    if request.method == "POST":
        _admin_post(db)
        return redirect(url_for("admin_settings"))
    return render_template("admin_settings.html", admin_nav=_admin_nav(),
                           hof_threshold=get_setting("hof_threshold"),
                           chat_min_posts=get_setting("chat_min_posts"),
                           chat_min_days=get_setting("chat_min_days"),
                           chat_intro_id=get_setting("chat_intro_id"),
                           chat_lore=get_setting("chat_lore"),
                           podcast_channel_id=get_setting("podcast_channel_id"),
                           podcast_title_filter=get_setting("podcast_title_filter"),
                           countdown_at=get_setting("countdown_at"),
                           countdown_label=get_setting("countdown_label"),
                           humiliation_at=get_setting("humiliation_at"),
                           humiliation_what=get_setting("humiliation_what"),
                           registration_open=get_setting("registration_open") == "1")


@app.route("/admin/users", methods=["GET", "POST"])
@admin_required
def admin_users():
    db = get_db()
    if request.method == "POST":
        _admin_post(db)
        return redirect(url_for("admin_users"))
    # Skeeps stays off this list: a stray "reset password" would give the
    # robot a real hash and the pick 'em engine would stop posting as it
    users = db.execute("SELECT * FROM users WHERE password_hash != '!'"
                       " ORDER BY handle COLLATE NOCASE").fetchall()
    # each blocked address, with the members who have posted from it
    blocked = []
    for r in db.execute("SELECT * FROM blocked_ips ORDER BY created_at DESC").fetchall():
        who = [x[0] for x in db.execute(
            "SELECT DISTINCT u.handle FROM messages m JOIN users u ON u.id = m.user_id"
            " WHERE m.ip_address = ? ORDER BY u.handle COLLATE NOCASE", (r["ip"],))]
        blocked.append(dict(r, who=who))
    return render_template("admin_users.html", admin_nav=_admin_nav(), users=users,
                           blocked=blocked, my_ip=client_ip())


@app.route("/games")
@login_required
def games():
    have = len(stadium_photos())
    return render_template("games.html", stadium_ready=have >= STADIUM_ROUNDS,
                           stadium_count=have)


@app.route("/games/stadiums")
@login_required
def stadium_game():
    db = get_db()
    uid = current_user()["id"]
    now = now_utc_iso()
    db.execute("INSERT OR IGNORE INTO stadium_scores (user_id, updated_at)"
               " VALUES (?, ?)", (uid, now))
    db.execute("UPDATE stadium_scores SET opens = opens + 1,"
               " first_at = COALESCE(first_at, ?), last_at = ?"
               " WHERE user_id = ?", (now, now, uid))
    db.commit()
    photos = stadium_photos()
    return render_template("stadium_game.html",
                           ready=len(photos) >= STADIUM_ROUNDS,
                           have=len(photos), rounds=STADIUM_ROUNDS)


@app.route("/games/stadiums/start", methods=["POST"])
@login_required
def stadium_start():
    photos = stadium_photos()
    pool = [s for s in load_stadiums() if stadium_key(s) in photos]
    if len(pool) < STADIUM_ROUNDS:
        return {"error": "no photos yet"}, 503
    picks = random.sample(pool, STADIUM_ROUNDS)
    token = secrets.token_urlsafe(18)
    with STADIUM_LOCK:
        _prune_stadium_games()
        STADIUM_GAMES[token] = {"picks": picks, "i": 0, "rounds": [],
                                "uid": current_user()["id"], "at": time.time()}
    return {"token": token, "round": 1, "of": STADIUM_ROUNDS,
            "photo": _photo_payload(picks[0], photos)}


def _photo_payload(s, photos):
    """What the browser gets before the guess: a picture and a credit, and
    nothing that names the place. The file is a random hex string precisely
    so the URL cannot give the answer away."""
    p = photos[stadium_key(s)]
    return {"url": url_for("stadium_photo", filename=p["file"]),
            "credit": p.get("credit") or "", "license": p.get("license") or "",
            "source": p.get("source") or ""}


@app.route("/games/stadiums/photo/<path:filename>")
@login_required
def stadium_photo(filename):
    return send_from_directory(PHOTO_DIR, filename)


@app.route("/games/stadiums/guess", methods=["POST"])
@login_required
def stadium_guess():
    d = request.get_json(silent=True) or {}
    token = d.get("token") or ""
    with STADIUM_LOCK:
        game = STADIUM_GAMES.get(token)
        if not game or game["uid"] != current_user()["id"]:
            return {"error": "expired"}, 410
        if game["i"] >= STADIUM_ROUNDS:
            return {"error": "finished"}, 409
        try:
            lat = float(d.get("lat"))
            lon = float(d.get("lon"))
        except (TypeError, ValueError):
            return {"error": "bad guess"}, 400
        if not (15 <= lat <= 60) or not (-140 <= lon <= -55):
            return {"error": "bad guess"}, 400
        s = game["picks"][game["i"]]
        miles = haversine_miles(lat, lon, s["lat"], s["lon"])
        points = stadium_points(miles)
        game["rounds"].append({"miles": miles, "points": points})
        game["i"] += 1
        game["at"] = time.time()
        done = game["i"] >= STADIUM_ROUNDS
        total = sum(r["points"] for r in game["rounds"])
        photos = stadium_photos()
        out = {
            "answer": {"team": s["team"], "stadium": s["stadium"],
                       "city": s["city"], "state": s["state"],
                       "lat": s["lat"], "lon": s["lon"]},
            "miles": round(miles, 1), "points": points, "total": total,
            "round": game["i"], "of": STADIUM_ROUNDS, "done": done,
        }
        if not done:
            out["next"] = _photo_payload(game["picks"][game["i"]], photos)
        else:
            STADIUM_GAMES.pop(token, None)
    if done:
        out["best"] = _record_stadium_game(game)
    return out


def _record_stadium_game(game):
    """Write the finished game down. Bests only ever improve."""
    db = get_db()
    uid = game["uid"]
    total = sum(r["points"] for r in game["rounds"])
    closest = min(r["miles"] for r in game["rounds"])
    hits = sum(1 for r in game["rounds"] if r["miles"] <= STADIUM_BULLSEYE)
    now = now_utc_iso()
    db.execute("INSERT OR IGNORE INTO stadium_scores (user_id, updated_at)"
               " VALUES (?, ?)", (uid, now))
    db.execute(
        "UPDATE stadium_scores SET games = games + 1, rounds = rounds + ?,"
        " best = MAX(best, ?), total = total + ?, bullseyes = bullseyes + ?,"
        " closest = CASE WHEN closest IS NULL OR closest > ? THEN ? ELSE closest END,"
        " last_at = ?, updated_at = ? WHERE user_id = ?",
        (len(game["rounds"]), total, total, hits, closest, closest, now, now, uid))
    db.commit()
    row = db.execute("SELECT best FROM stadium_scores WHERE user_id = ?",
                     (uid,)).fetchone()
    return row["best"] if row else total


@app.route("/games/stadiums/leaderboard")
@login_required
def stadium_leaderboard():
    rows = get_db().execute(
        "SELECT s.*, u.handle FROM stadium_scores s JOIN users u ON u.id = s.user_id"
        " WHERE s.games > 0 ORDER BY s.best DESC, s.closest ASC").fetchall()
    return render_template("stadium_leaderboard.html", rows=rows,
                           rounds=STADIUM_ROUNDS)


# Two API calls now cover a whole batch, so the limit is download time, not
# request count. Gunicorn's default timeout is 30s and this board runs a
# single worker — the fetch stops itself at 20s and leaves the rest.
PHOTO_BATCH = 30


@app.route("/admin/games", methods=["GET", "POST"])
@admin_required
def admin_games():
    """Who is playing, and the Stadium Guesser's photo shelf.

    Photos are fetched a dozen at a time and every result is shown, because
    matching an article to a stadium is a guess and some of them will be
    wrong. Throwing one back is a click.
    """
    db = get_db()
    if request.method == "POST":
        action = request.form.get("action")
        if action == "fetch_photos":
            have = stadium_photos()
            todo = [s for s in load_stadiums() if stadium_key(s) not in have]
            found, failed, looked = fetch_stadium_photos(todo[:PHOTO_BATCH])
            total = save_stadium_photos(found) if found else len(have)
            flash("Fetched %d picture%s. %d stadium%s now have one, %d to go."
                  % (len(found), "" if len(found) == 1 else "s", total,
                     "" if total == 1 else "s", max(0, len(todo) - len(found))),
                  "success" if found else "message")
            for f in failed[:6]:
                flash("No picture: " + f)
        elif action == "recheck_photos":
            checked, dropped, total = recheck_stadium_photos()
            if not checked:
                flash("Nothing left to re-check &mdash; every picture on the "
                      "shelf has already been matched against the map.")
            else:
                flash("Checked %d against the map, dropped %d that were "
                      "somewhere else. %d left on the shelf."
                      % (checked, dropped, total),
                      "success" if dropped else "message")
        elif action == "drop_photo":
            key = request.form.get("key") or ""
            if drop_stadium_photo(key):
                flash("Dropped that one. The next fetch will look again.")
        return redirect(url_for("admin_games"))

    members = db.execute("SELECT COUNT(*) c FROM users"
                         " WHERE password_hash != '!'").fetchone()["c"]
    week_ago = (datetime.now(timezone.utc) - timedelta(days=7)).isoformat()

    def tally_for(table, extra=None):
        rows = db.execute(
            "SELECT t.*, u.handle FROM %s t JOIN users u ON u.id = t.user_id"
            " ORDER BY t.last_at DESC, t.updated_at DESC" % table).fetchall()
        t = {"members": members, "opened": len(rows),
             "played": sum(1 for r in rows if r["games"]),
             "games": sum(r["games"] for r in rows),
             "this_week": sum(1 for r in rows if (r["last_at"] or "") >= week_ago),
             "looked_only": sum(1 for r in rows if not r["games"])}
        if extra:
            t.update(extra(rows))
        return rows, t

    bowl_rows, bowl = tally_for(
        "bowl_scores", lambda rs: {"seasons": sum(1 for r in rs if r["seasons"])})
    sg_rows, sg = tally_for("stadium_scores")

    photos = stadium_photos()
    shelf = []
    for s in load_stadiums():
        p = photos.get(stadium_key(s))
        if p:
            shelf.append({"key": stadium_key(s), "team": s["team"],
                          "stadium": s["stadium"],
                          "city": "%s, %s" % (s["city"], s["state"]),
                          "url": url_for("stadium_photo", filename=p["file"]),
                          "credit": p.get("credit", ""),
                          "license": p.get("license", ""),
                          "source": p.get("source", ""),
                          "wiki": p.get("wiki", ""),
                          "miles_off": p.get("miles_off")})
    return render_template("admin_games.html", admin_nav=_admin_nav(),
                           bowl_rows=bowl_rows, bowl=bowl,
                           sg_rows=sg_rows, sg=sg, shelf=shelf,
                           total_stadiums=len(load_stadiums()),
                           needed=STADIUM_ROUNDS, batch=PHOTO_BATCH)


@app.route("/admin/pickem")
@admin_required
def admin_pickem():
    """The Skeeps pick 'em: what this week's lookup last saw, the threads
    posted so far, and the by-hand form for when ESPN has nothing to say."""
    db = get_db()
    with WEEK_LOCK:
        why = WEEK_CACHE.get("why")
        game = WEEK_CACHE.get("game")
    games = db.execute(
        "SELECT g.id, g.team_a, g.team_b, g.final_a, g.final_b, g.kickoff_at,"
        " g.created_at, m.id message_id, m.subject, m.author_name,"
        " (SELECT COUNT(*) FROM game_picks p WHERE p.game_id = g.id) picks"
        " FROM games g JOIN messages m ON m.id = g.message_id"
        " ORDER BY g.created_at DESC LIMIT 20").fetchall()
    return render_template("admin_pickem.html", admin_nav=_admin_nav(),
                           why=why, game=game, games=games)


@app.route("/admin/backups")
@admin_required
def admin_backups():
    snapshots = sorted(BACKUP_DIR.glob("board-*.db.gz"), reverse=True) \
        if BACKUP_DIR.exists() else []
    return render_template("admin_backups.html", admin_nav=_admin_nav(),
                           snapshots=[{"name": p.name,
                                       "mb": round(p.stat().st_size / 1e6, 2)}
                                      for p in snapshots])


@app.route("/admin/backup")
@admin_required
def admin_backup():
    """Full offsite backup: consistent database copy plus every upload."""
    import tarfile
    import tempfile
    stamp = datetime.now(timezone.utc).astimezone(BOARD_TZ).strftime("%Y-%m-%d")
    snap = tempfile.NamedTemporaryFile(delete=False, suffix=".db")
    snap.close()
    bundle = tempfile.NamedTemporaryFile(delete=False, suffix=".tar.gz")
    bundle.close()
    try:
        snapshot_db_to(snap.name)
        with tarfile.open(bundle.name, "w:gz") as tar:
            tar.add(snap.name, arcname="board.db")
            if UPLOAD_DIR.exists():
                tar.add(UPLOAD_DIR, arcname="uploads")
    finally:
        os.unlink(snap.name)
    resp = send_file(bundle.name, as_attachment=True,
                     download_name=f"victors-backup-{stamp}.tar.gz")
    resp.call_on_close(lambda: os.unlink(bundle.name))
    return resp


@app.route("/admin/backup/nightly/<name>")
@admin_required
def admin_backup_nightly(name):
    if not re.fullmatch(r"board-\d{4}-\d{2}-\d{2}\.db\.gz", name) \
            or not (BACKUP_DIR / name).exists():
        abort(404)
    return send_file(BACKUP_DIR / name, as_attachment=True, download_name=name)


HOF_FEATURED = 3   # newest enshrinements shown in full; the rest file by year


@app.route("/hof")
def hof():
    rows = get_db().execute(
        "SELECT * FROM messages WHERE hof_at IS NOT NULL" + hidden() +
        " ORDER BY hof_at DESC").fetchall()
    featured = rows[:HOF_FEATURED]
    archive = {}   # year (newest first) -> posts, also newest first
    for r in rows[HOF_FEATURED:]:
        year = (r["hof_at"] or "")[:4] or "—"
        archive.setdefault(year, []).append(r)
    return render_template("hof.html", posts=featured, archive=archive,
                           total=len(rows))


@app.route("/hof/nominate/<int:message_id>", methods=["POST"])
@login_required
def hof_nominate(message_id):
    db = get_db()
    msg = db.execute("SELECT * FROM messages WHERE id = ?", (message_id,)).fetchone()
    if msg is None:
        abort(404)
    user = current_user()
    existing = db.execute(
        "SELECT id FROM hof_votes WHERE message_id = ? AND user_id = ?",
        (message_id, user["id"])).fetchone()
    if existing:
        db.execute("DELETE FROM hof_votes WHERE id = ?", (existing["id"],))
        flash("Nomination withdrawn.")
    else:
        db.execute(
            "INSERT INTO hof_votes (message_id, user_id, created_at) VALUES (?, ?, ?)",
            (message_id, user["id"], now_utc_iso()))
        count = db.execute("SELECT COUNT(*) c FROM hof_votes WHERE message_id = ?",
                           (message_id,)).fetchone()["c"]
        threshold = int(get_setting("hof_threshold") or 5)
        if count >= threshold and not msg["hof_at"]:
            db.execute("UPDATE messages SET hof_at = ? WHERE id = ?",
                       (now_utc_iso(), message_id))
            flash("🏆 THE PEOPLE HAVE SPOKEN — this post is enshrined in the "
                  "Hall of Fame.")
        else:
            flash(f"🏆 Nominated for the Hall of Fame ({count} of {threshold} "
                  f"votes needed).")
    db.commit()
    return redirect(url_for("message", message_id=message_id))


@app.route("/admin/hof/<int:message_id>", methods=["POST"])
@admin_required
def hof_toggle(message_id):
    db = get_db()
    msg = db.execute("SELECT * FROM messages WHERE id = ?", (message_id,)).fetchone()
    if msg is None:
        abort(404)
    if msg["hof_at"]:
        db.execute("UPDATE messages SET hof_at = NULL WHERE id = ?", (message_id,))
        flash("Removed from the Hall of Fame.")
    else:
        db.execute("UPDATE messages SET hof_at = ? WHERE id = ?",
                   (now_utc_iso(), message_id))
        flash("🏆 Enshrined in the Hall of Fame.")
    db.commit()
    return redirect(url_for("message", message_id=message_id))


@app.route("/admin/pin/<int:message_id>", methods=["POST"])
@admin_required
def pin_message(message_id):
    db = get_db()
    msg = db.execute("SELECT * FROM messages WHERE id = ?", (message_id,)).fetchone()
    if msg is None:
        abort(404)
    # any post pins, a reply too: the header links to it, not its thread
    db.execute("UPDATE messages SET pinned = ? WHERE id = ?",
               (0 if msg["pinned"] else 1, message_id))
    db.commit()
    flash("Unpinned." if msg["pinned"] else "Pinned to the top of the board.")
    return redirect(url_for("message", message_id=message_id))


@app.route("/admin/chatonly/<int:message_id>", methods=["POST"])
@admin_required
def chat_only_toggle(message_id):
    """A thread for the chat-eligible only: it leaves the front page,
    search, the feed, the pinned row and the MCP server for everyone else,
    and its address answers 404. The whole thread goes together, and new
    replies inherit the mark."""
    db = get_db()
    msg = db.execute("SELECT * FROM messages WHERE id = ?", (message_id,)).fetchone()
    if msg is None:
        abort(404)
    now_only = 0 if msg["chat_only"] else 1
    db.execute("UPDATE messages SET chat_only = ? WHERE thread_id = ?",
               (now_only, msg["thread_id"]))
    db.commit()
    flash("This thread is now for the chat-eligible only." if now_only
          else "This thread is open to everyone again.")
    return redirect(url_for("message", message_id=message_id))


def purge_messages(db, ids):
    """Remove messages and everything hanging off them. Shared by the admin
    delete (a whole subtree) and a member deleting their own post."""
    marks = ",".join("?" * len(ids))
    db.execute(f"DELETE FROM poll_votes WHERE poll_id IN "
               f"(SELECT id FROM polls WHERE message_id IN ({marks}))", ids)
    db.execute(f"DELETE FROM poll_picks WHERE poll_id IN "
               f"(SELECT id FROM polls WHERE message_id IN ({marks}))", ids)
    db.execute(f"DELETE FROM poll_options WHERE poll_id IN "
               f"(SELECT id FROM polls WHERE message_id IN ({marks}))", ids)
    db.execute(f"DELETE FROM polls WHERE message_id IN ({marks})", ids)
    db.execute(f"DELETE FROM game_picks WHERE game_id IN "
               f"(SELECT id FROM games WHERE message_id IN ({marks}))", ids)
    db.execute(f"DELETE FROM games WHERE message_id IN ({marks})", ids)
    db.execute(f"DELETE FROM hof_votes WHERE message_id IN ({marks})", ids)
    db.execute(f"DELETE FROM message_reads WHERE message_id IN ({marks})", ids)
    db.execute(f"DELETE FROM messages WHERE id IN ({marks})", ids)
    db.commit()


def _after_delete(msg):
    if msg["parent_id"]:
        return redirect(url_for("message", message_id=msg["parent_id"]))
    return redirect(url_for("index", board_name=msg["board"]))


@app.route("/admin/delete/<int:message_id>", methods=["POST"])
@admin_required
def delete_message(message_id):
    db = get_db()
    msg = db.execute("SELECT * FROM messages WHERE id = ?", (message_id,)).fetchone()
    if msg is None:
        abort(404)
    # delete the message and all descendants
    ids = [message_id]
    frontier = [message_id]
    while frontier:
        marks = ",".join("?" * len(frontier))
        children = [r["id"] for r in db.execute(
            f"SELECT id FROM messages WHERE parent_id IN ({marks})", frontier)]
        ids.extend(children)
        frontier = children
    purge_messages(db, ids)
    flash(f"Deleted {len(ids)} message(s).")
    return _after_delete(msg)


@app.route("/delete/<int:message_id>", methods=["POST"])
@login_required
def delete_own(message_id):
    """A member taking back their own post. Only while nobody has replied:
    once someone has, the post is part of a conversation that isn't only
    theirs any more, and the same goes for anything the board enshrined."""
    db = get_db()
    msg = db.execute("SELECT * FROM messages WHERE id = ?", (message_id,)).fetchone()
    if msg is None:
        abort(404)
    if msg["user_id"] != current_user()["id"]:
        abort(403)
    if msg["hof_at"]:
        flash("That one's in the Hall of Fame. It belongs to the board now.")
        return redirect(url_for("message", message_id=message_id))
    if db.execute("SELECT 1 FROM messages WHERE parent_id = ? LIMIT 1",
                  (message_id,)).fetchone():
        flash("Someone has already replied, so this one stays. You can still edit it.")
        return redirect(url_for("message", message_id=message_id))
    purge_messages(db, [message_id])
    flash("Post deleted.")
    return _after_delete(msg)


init_db()

# The evening of November 30 the chat gate asked newcomers to introduce
# themselves, and thirty-odd intro threads filled the front page in two
# hours. Nikos asked for a megathread and the strays folded into it; he
# can't click as himself from the session that built this, so the first
# boot after the deploy does it under his handle, once, and leaves a
# setting behind so no later boot repeats it.
INTRO_FOLD_IDS = (108684, 108699, 108701, 108703, 108710, 108716, 108721, 108722, 108727,
                  108751, 108754, 108764, 108770, 108771, 108775, 108776, 108785, 108789,
                  108791, 108793, 108794, 108803, 108806, 108857, 108864, 108891, 108897,
                  108922, 108931, 108946, 108947, 108970)
INTRO_MEGA_SUBJECT = "Intros go here"
INTRO_MEGA_BODY = ("New to the board? Reply in this thread: who you are, how long you've "
                   "been reading, what you do. An admin reads these and opens chat.")


def intro_fold_once():
    db = sqlite3.connect(DB_PATH)
    db.row_factory = sqlite3.Row
    try:
        if db.execute("SELECT 1 FROM settings WHERE key = 'intro_fold_done'").fetchone():
            return
        nikos = db.execute("SELECT * FROM users WHERE handle = 'Nikos' AND is_admin = 1").fetchone()
        roots = [r for r in (db.execute(
            "SELECT * FROM messages WHERE id = ? AND parent_id IS NULL AND board = 'main'"
            " AND created_at >= '2026-11-30'", (i,)).fetchone() for i in INTRO_FOLD_IDS)
            if r is not None and INTRO_RE.search(r["subject"] or "")]
        # only the real board has these; a fresh or test database never will
        if nikos is None or len(roots) < 20:
            return
        now = now_utc_iso()
        cur = db.execute(
            "INSERT INTO messages (thread_id, parent_id, subject, body, author_name, user_id,"
            " created_at, board, pinned) VALUES (NULL, NULL, ?, ?, ?, ?, ?, 'main', 1)",
            (INTRO_MEGA_SUBJECT, INTRO_MEGA_BODY, nikos["handle"], nikos["id"], now))
        mega_id = cur.lastrowid
        db.execute("UPDATE messages SET thread_id = ? WHERE id = ?", (mega_id, mega_id))
        mega = db.execute("SELECT * FROM messages WHERE id = ?", (mega_id,)).fetchone()
        n = sum(1 for r in roots if fold_thread(db, r, mega))
        db.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('chat_intro_id', ?)", (str(mega_id),))
        db.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('intro_fold_done', ?)",
                   ("%s: thread %d, %d folded" % (now, mega_id, n),))
        db.commit()
        print("intro_fold_once: thread %d, %d folded" % (mega_id, n), flush=True)
    finally:
        db.close()


try:
    intro_fold_once()
except Exception as e:   # never keep the board from booting over this
    print("intro_fold_once failed: %r" % (e,), flush=True)


def links_once():
    """The header's outside links (MGoBlog, UMHoops, BB90) become the one
    word Links, pointing at the page. Once; the admin can change it after."""
    db = sqlite3.connect(DB_PATH)
    try:
        if db.execute("SELECT 1 FROM settings WHERE key = 'links_page_done'").fetchone():
            return
        db.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('links_html', ?)",
                   (DEFAULT_SETTINGS["links_html"],))
        db.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('links_page_done', ?)", (now_utc_iso(),))
        db.commit()
    finally:
        db.close()


try:
    links_once()
except Exception as e:
    print("links_once failed: %r" % (e,), flush=True)

# Before the guestbook had a page of its own, the 1995 home page sent
# "Sign my guestbook!" to the post form, and these threads are what members
# signed with. Their lines go into the guestbook under the same names and
# times. The threads themselves stay where they are.
GUEST_GRANDFATHER = (123971, 124047)
GUEST_GRANDFATHER_2 = (124000, 124026)   # two more, which Nick counted as signings


def guestbook_grandfather_once(key="guestbook_grandfathered", ids=None):
    ids = GUEST_GRANDFATHER if ids is None else ids
    db = sqlite3.connect(DB_PATH)
    try:
        if db.execute("SELECT 1 FROM settings WHERE key = ?", (key,)).fetchone():
            return
        for mid in ids:
            m = db.execute("SELECT subject, author_name, user_id, created_at FROM messages"
                           " WHERE id = ? AND user_id IS NOT NULL", (mid,)).fetchone()
            if m is None:
                continue
            text = re.sub(r"\s*(\*+|\(?n/?m\)?)\s*$", "", m[0], flags=re.I).strip()[:GUEST_MAX]
            if text:
                db.execute("INSERT INTO guestbook (user_id, handle, text, created_at) VALUES (?, ?, ?, ?)",
                           (m[2], m[1], text, m[3]))
        db.execute("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", (key, now_utc_iso()))
        db.commit()
    finally:
        db.close()


try:
    guestbook_grandfather_once()
    guestbook_grandfather_once("guestbook_grandfathered_2", GUEST_GRANDFATHER_2)
except Exception as e:
    print("guestbook_grandfather_once failed: %r" % (e,), flush=True)
# one line in the log at every boot, so the disk can be read from outside
try:
    print("disk_mb", json.dumps(disk_report()), flush=True)
except Exception:
    pass

# The board as an MCP server: an AI assistant can search the archive and read
# threads over the network, read-only, at /mcp. Its own connection is opened
# in SQLite's read-only mode, so nothing there can write no matter what.
# Set MCP_TOKEN to require a bearer token; unset, it's as public as the board.
from mcp_server import register_mcp

register_mcp(app, DB_PATH, SITE_URL, os.environ.get("MCP_TOKEN"))

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 8080)), debug=False)
