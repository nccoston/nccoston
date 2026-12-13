"""The 1995 home page's guestbook is its own page with its own table: a line
signed there is never a post, so it shows on no board, search or feed.

    python3 victors-board/tests/guestbook_test.py
"""
import os, sys, tempfile
from pathlib import Path

os.environ["DATA_DIR"] = tempfile.mkdtemp(prefix="gb_")
APP = Path(__file__).resolve().parents[1] / "app"
sys.path.insert(0, str(APP))
import app as appmod
from werkzeug.security import generate_password_hash

appmod.app.config["TESTING"] = True
fails = []
with appmod.app.app_context():
    appmod.init_db()
    db = appmod.get_db()
    for h, adm, ban in (("Nikos", 1, 0), ("Ken", 0, 0), ("Troll", 0, 0)):
        db.execute("INSERT INTO users (handle, password_hash, created_at, is_admin, is_banned) VALUES (?, ?, ?, ?, ?)",
                   (h, generate_password_hash("pw"), appmod.now_utc_iso(), adm, ban))
    db.commit()


def client(h=None):
    c = appmod.app.test_client()
    if h:
        c.post("/login", data={"handle": h, "password": "pw"})
    return c


def rows():
    with appmod.app.app_context():
        return [dict(r) for r in appmod.get_db().execute("SELECT * FROM guestbook ORDER BY id").fetchall()]


def messages():
    with appmod.app.app_context():
        return appmod.get_db().execute("SELECT COUNT(*) c FROM messages").fetchone()["c"]


nikos, ken, troll, anon = client("Nikos"), client("Ken"), client("Troll"), client()
before = messages()

# anyone can read it; only a member gets the box
r = anon.get("/guestbook")
h = r.get_data(as_text=True)
if r.status_code != 200 or "<h2>Guestbook</h2>" not in h or 'name="text"' in h or "/login?next=/guestbook" not in h.replace("%2F", "/"):
    fails.append("the logged-out page: %d" % r.status_code)
r = anon.post("/guestbook", data={"text": "first"})
if r.status_code != 302 or "/login" not in r.headers.get("Location", "") or rows():
    fails.append("a logged-out reader signed, or wasn't sent to log in")
if 'name="text"' not in ken.get("/guestbook").get_data(as_text=True):
    fails.append("a member has no box to sign in")

# a member signs: a tidy line under their handle, and not a post anywhere
r = ken.post("/guestbook", data={"text": "  cool   site!!  <b>hail</b> "})
if r.status_code != 302 or not r.headers.get("Location", "").endswith("/guestbook"):
    fails.append("signing did not come back to the guestbook: %d %r" % (r.status_code, r.headers.get("Location")))
got = rows()
if len(got) != 1 or got[0]["handle"] != "Ken" or got[0]["text"] != "cool site!! <b>hail</b>":
    fails.append("the entry is wrong: %r" % got)
h = anon.get("/guestbook").get_data(as_text=True)
if "<b>Ken</b>: cool site!! &lt;b&gt;hail&lt;/b&gt;" not in h:
    fails.append("the entry is not on the page, or its markup was not shown as text")
if messages() != before:
    fails.append("signing the guestbook made a post")
for path in ("/", "/search?q=cool+site", "/rss"):
    if "cool site!!" in anon.get(path, follow_redirects=True).get_data(as_text=True):
        fails.append("the guestbook line shows on %s" % path)

# one line a minute each; empty ones and long ones are handled
ken.post("/guestbook", data={"text": "me again"})
if len(rows()) != 1:
    fails.append("a second line inside the minute was taken")
appmod.GUEST_LAST.clear()
ken.post("/guestbook", data={"text": "   "})
if len(rows()) != 1:
    fails.append("an empty line was taken")
ken.post("/guestbook", data={"text": "y" * 500})
got = rows()
if len(got) != 2 or len(got[1]["text"]) != appmod.GUEST_MAX:
    fails.append("a long line was not cut to %d" % appmod.GUEST_MAX)
# newest first
h = anon.get("/guestbook").get_data(as_text=True)
if h.find("yyyy") > h.find("cool site!!"):
    fails.append("the newest line is not first")

# a banned member can't sign
with appmod.app.app_context():
    appmod.get_db().execute("UPDATE users SET is_banned = 1 WHERE handle = 'Troll'"); appmod.get_db().commit()
troll.post("/guestbook", data={"text": "izzo rules"})
if len(rows()) != 2:
    fails.append("a banned member signed")

# only an admin removes a line
first = rows()[0]["id"]
if "/delete" in ken.get("/guestbook").get_data(as_text=True) or ken.post("/guestbook/%d/delete" % first).status_code != 403 or len(rows()) != 2:
    fails.append("a member can delete a line")
if "/guestbook/%d/delete" % first not in nikos.get("/guestbook").get_data(as_text=True):
    fails.append("the admin has no delete")
nikos.post("/guestbook/%d/delete" % first)
if [r["id"] for r in rows()] == [first] or len(rows()) != 1:
    fails.append("the admin's delete did not remove the line")

# the threads members signed with before the page existed are carried over, once:
# same name, same time, the topic-only star dropped, and the threads left alone
with appmod.app.app_context():
    db = appmod.get_db()
    kid = db.execute("SELECT id FROM users WHERE handle = 'Ken'").fetchone()["id"]
    ids = []
    for subject, when in (("hello welcome to the world!", "2026-12-12T23:30:00+00:00"),
                          ("Guest book signed. *", "2026-12-13T01:34:00+00:00")):
        cur = db.execute("INSERT INTO messages (subject, body, author_name, user_id, created_at, board)"
                         " VALUES (?, '', 'Ken', ?, ?, 'main')", (subject, kid, when))
        db.execute("UPDATE messages SET thread_id = id WHERE id = ?", (cur.lastrowid,))
        ids.append(cur.lastrowid)
    db.execute("DELETE FROM settings WHERE key = 'guestbook_grandfathered'")
    db.commit()
appmod.GUEST_GRANDFATHER = tuple(ids) + (999999,)
had, posts = len(rows()), messages()
appmod.guestbook_grandfather_once()
got = rows()[had:]
if [(g["handle"], g["text"], g["created_at"]) for g in got] != [
        ("Ken", "hello welcome to the world!", "2026-12-12T23:30:00+00:00"),
        ("Ken", "Guest book signed.", "2026-12-13T01:34:00+00:00")]:
    fails.append("the old signings were not carried over as they were: %r" % got)
appmod.guestbook_grandfather_once()
if len(rows()) != had + 2 or messages() != posts:
    fails.append("carrying over ran twice, or touched the threads")
if "Guest book signed." not in anon.get("/guestbook").get_data(as_text=True):
    fails.append("a carried-over line is not on the page")
# a second batch, under its own mark, lands between the first two by its time
with appmod.app.app_context():
    db = appmod.get_db()
    cur = db.execute("INSERT INTO messages (subject, body, author_name, user_id, created_at, board)"
                     " VALUES ('What a RAD website*', '', 'Ken', ?, '2026-12-13T00:23:00+00:00', 'main')", (kid,))
    db.execute("DELETE FROM settings WHERE key = 'guestbook_grandfathered_2'")   # set at boot, on the empty board
    db.commit()
    late = cur.lastrowid
appmod.guestbook_grandfather_once("guestbook_grandfathered_2", (late,))
appmod.guestbook_grandfather_once("guestbook_grandfathered_2", (late,))
h = anon.get("/guestbook").get_data(as_text=True)
if len(rows()) != had + 3 or not h.find("Guest book signed.") < h.find("What a RAD website") < h.find("hello welcome to the world!"):
    fails.append("the second batch was not added once, in its place by time: %d rows, had %d, at %d %d %d" % (len(rows()), had, h.find("Guest book signed."), h.find("What a RAD website"), h.find("hello welcome to the world!")))
if "What a RAD website*" in h:
    fails.append("the second batch kept its topic-only star")

# the 1995 page sends people here, not to the post form
js = (APP / "static" / "1995.js").read_text()
if 'href="/post"' in js or js.count('href="/guestbook"') != 2:
    fails.append("the 1995 page still sends the guestbook to the post form")

print("FAILURES:\n  " + "\n  ".join(fails) if fails else "ALL PASS")
sys.exit(1 if fails else 0)
