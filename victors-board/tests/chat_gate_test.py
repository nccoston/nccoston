"""Chat is for people who post, and there are three doors: the post line
(100 to start), a lore question for anyone under it, and an admin's
say-so. A member below the line sees how far off they are and the chat
routes refuse them; posting enough opens it; a right answer opens it for
good and a wrong one deals another question, five wrong an hour and the
quiz waits; an admin lets a member in or out from the Users page; the
admin sets the line and the questions; 0 opens it to all.

    python3 victors-board/tests/chat_gate_test.py
"""
import os, sys, tempfile
from pathlib import Path

os.environ["DATA_DIR"] = tempfile.mkdtemp(prefix="cg_")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import app as appmod
from werkzeug.security import generate_password_hash

appmod.app.config["TESTING"] = True
fails = []
with appmod.app.app_context():
    appmod.init_db()
    db = appmod.get_db()
    from datetime import datetime, timedelta, timezone
    old = (datetime.now(timezone.utc) - timedelta(days=40)).replace(tzinfo=None).isoformat(timespec="seconds")
    for handle, admin, made in (("Nikos", 1, old), ("newguy", 0, old), ("lurker", 0, old),
                                ("guesser", 0, old), ("fresh", 0, appmod.now_utc_iso())):
        db.execute("INSERT INTO users (handle, password_hash, created_at, is_admin) VALUES (?, ?, ?, ?)",
                   (handle, generate_password_hash("pw"), made, admin))
    db.commit()
    appmod.set_setting("chat_lore", "")   # the quiz comes later in this test
c = appmod.app.test_client()
CHAT_JSON = ("/chat/messages",)
CHAT_POSTS = ("/chat/send", "/chat/vote", "/chat/voice/join", "/chat/voice/status")
SETTINGS = {"site_title": "The Victors", "header_html": "", "links_html": "", "hof_threshold": "5", "chat_min_days": "30", "chat_intro_id": "",
            "podcast_channel_id": "", "podcast_title_filter": "", "countdown_at": "", "countdown_label": "",
            "humiliation_at": "", "humiliation_what": "", "action": "settings"}


def login(h):
    c.get("/logout")
    c.post("/login", data={"handle": h, "password": "pw"})


def page():
    r = c.get("/chat")
    return r.status_code, r.get_data(as_text=True)


# logged out: still a login redirect, as before
if c.get("/chat").status_code != 302:
    fails.append("logged-out chat is not a login redirect")

# door 1: the post line. A brand-new member is told; the routes refuse
login("newguy")
code, h = page()
if code != 403 or "opens after 100 posts on the board and 30 days as a member" not in h \
        or "100 posts away" not in h:
    fails.append("a new member is not told the line: %s %r" % (code, h[:80]))
# a 40-day member is short only on posts; a brand-new one is short on both
if "days away" in h:
    fails.append("a 40-day member was told they are short on days")
login("fresh")
h = page()[1]
if "100 posts and 30 days away" not in h:
    fails.append("a brand-new member is not told both gaps: %r" % h[-500:])
login("newguy")
if "chat-messages" in h:
    fails.append("the room's markup leaked to a gated member")
if "Or answer this" in h:
    fails.append("a quiz showed with no questions set")
if "introduce yourself" not in h:
    fails.append("the introduction door is not mentioned")
for p in CHAT_JSON:
    if c.get(p).status_code != 403:
        fails.append("%s let a gated member in" % p)
for p in CHAT_POSTS:
    if c.post(p, data={"text": "hi"}).status_code != 403:
        fails.append("%s let a gated member in" % p)
if c.post("/chat/lore", data={"q": "0", "answer": "x"}).status_code != 302:
    fails.append("an answer with no quiz did not just bounce")

# lower the line to 5 for the count check
login("Nikos")
c.post("/admin/settings", data=dict(SETTINGS, chat_min_posts="5", chat_lore=""), follow_redirects=True)
login("newguy")
for i in range(4):
    c.post("/post", data={"board": "main", "subject": "post %d *" % i, "body": ""})
if "1 post away" not in page()[1]:
    fails.append("the count does not move with posts")
c.post("/post", data={"board": "main", "subject": "post 5 *", "body": ""})
code, h = page()
if code != 200 or "chat-messages" not in h:
    fails.append("five posts did not open the room: %s" % code)
if c.get("/chat/messages").status_code != 200:
    fails.append("the messages route stayed shut after five posts")
login("fresh")
for i in range(6):
    c.post("/post", data={"board": "main", "subject": "grind %d *" % i, "body": ""})
code, h = page()
if code != 403 or "30 days away" not in h or "posts" in h.split("You're")[1][:30]:
    fails.append("a new account with enough posts was not held by the days: %s %r" % (code, h.split("You're")[1][:60]))
login("Nikos")
c.post("/admin/settings", data=dict(SETTINGS, chat_min_posts="5", chat_min_days="0", chat_lore=""), follow_redirects=True)
login("fresh")
if page()[0] != 200:
    fails.append("0 days did not waive the age")
login("Nikos")
c.post("/admin/settings", data=dict(SETTINGS, chat_min_posts="5", chat_min_days="30", chat_lore=""), follow_redirects=True)

# door 2: the lore question
login("Nikos")
lore = "Who is the Ceremonial Moderator? | the wino | wino\nWhat year did the board start? | 1995"
c.post("/admin/settings", data=dict(SETTINGS, chat_min_posts="100", chat_lore=lore), follow_redirects=True)
st = c.get("/admin/settings").get_data(as_text=True)
if "Who is the Ceremonial Moderator?" not in st or 'name="chat_min_posts" value="100"' not in st:
    fails.append("the admin page does not show the quiz and line")
login("lurker")
code, h = page()
if code != 403 or "Or answer this:" not in h or 'name="q"' not in h:
    fails.append("the quiz did not show: %r" % h[-400:])
# answer the question the page dealt, with odd case and punctuation
import re
q = int(re.search(r'name="q" value="(\d+)"', h).group(1))
answer = {0: "THE Wino!", 1: "1995."}[q]
r = c.post("/chat/lore", data={"q": q, "answer": "definitely wrong"}, follow_redirects=True)
if "Nope." not in r.get_data(as_text=True) or page()[0] != 403:
    fails.append("a wrong answer did not say Nope and keep the gate")
r = c.post("/chat/lore", data={"q": q, "answer": answer}, follow_redirects=True)
h = r.get_data(as_text=True)
if "Welcome in" not in h or "chat-messages" not in h:
    fails.append("a right answer did not open the room: %r" % h[:200])
if c.get("/chat/messages").status_code != 200:
    fails.append("the routes stayed shut after a right answer")
with appmod.app.app_context():
    if not appmod.get_db().execute("SELECT chat_ok FROM users WHERE handle = 'lurker'").fetchone()[0]:
        fails.append("the pass was not kept")
# five wrong in an hour and the quiz waits
login("guesser")
for i in range(5):
    c.post("/chat/lore", data={"q": 0, "answer": "wrong %d" % i})
code, h = page()
if "breather" not in h or 'name="q"' in h:
    fails.append("five wrong answers did not pause the quiz")
r = c.post("/chat/lore", data={"q": 0, "answer": "wino"}, follow_redirects=True)
if page()[0] != 403:
    fails.append("a right answer got in during the pause")

# door 3: an admin lets a member in, and out again
login("Nikos")
with appmod.app.app_context():
    gid = appmod.get_db().execute("SELECT id FROM users WHERE handle = 'guesser'").fetchone()[0]
users = c.get("/admin/users").get_data(as_text=True)
if "Let into chat" not in users:
    fails.append("the users page lacks the chat switch")
c.post("/admin/users", data={"action": "chat_in", "user_id": gid}, follow_redirects=True)
if ">chat<" not in c.get("/admin/users").get_data(as_text=True):
    fails.append("the users page does not flag a member let in")
login("guesser")
if page()[0] != 200:
    fails.append("an admin's say-so did not open the room")
login("Nikos")
c.post("/admin/users", data={"action": "chat_out", "user_id": gid}, follow_redirects=True)
login("guesser")
if page()[0] != 403:
    fails.append("shutting out did not close the room")

# newcomers are told to start a thread introducing themselves; with an intro
# megathread set, to reply in it
login("fresh")
h = page()[1]
if "introduce yourself" not in h or 'href="/post"' not in h:
    fails.append("the introduction door is not offered: %r" % h[-500:])
login("Nikos")
c.post("/post", data={"board": "main", "subject": "Introduce yourself here", "body": "Who are you?"})
with appmod.app.app_context():
    iid = appmod.get_db().execute("SELECT id FROM messages WHERE subject = 'Introduce yourself here'").fetchone()[0]
c.post("/admin/settings", data=dict(SETTINGS, chat_min_posts="100", chat_lore="", chat_intro_id=str(iid)), follow_redirects=True)
login("fresh")
h = page()[1]
if ('href="/post/%d"' % iid) not in h or "reply in the intro thread" not in h:
    fails.append("the megathread is not offered: %r" % h[-500:])
login("Nikos")
c.post("/admin/settings", data=dict(SETTINGS, chat_min_posts="100", chat_lore="", chat_intro_id="junk"), follow_redirects=True)
if 'name="chat_intro_id" value="%d"' % iid not in c.get("/admin/settings").get_data(as_text=True):
    fails.append("a junk thread number was accepted")
c.post("/admin/settings", data=dict(SETTINGS, chat_min_posts="100", chat_lore="", chat_intro_id=""), follow_redirects=True)
login("fresh")
if 'href="/post"' not in page()[1]:
    fails.append("blank did not fall back to start a thread")

# an admin always gets in; 0 opens it to everyone; junk is ignored
login("Nikos")
if page()[0] != 200:
    fails.append("the admin was gated")
c.post("/admin/settings", data=dict(SETTINGS, chat_min_posts="0", chat_lore=""), follow_redirects=True)
c.post("/admin/settings", data=dict(SETTINGS, chat_min_posts="abc", chat_lore=""), follow_redirects=True)
login("guesser")
if page()[0] != 200:
    fails.append("0 did not open the room to everyone")

print("FAILURES:\n  " + "\n  ".join(fails) if fails else "ALL PASS")
sys.exit(1 if fails else 0)
