"""A thread for the chat-eligible only: an admin marks it, and for
everyone else it leaves the front page, search, the feed, the pinned row,
the Hall of Fame and the MCP server, and its address answers 404. The
eligible see it with a lock. Replies inherit the mark. Unmarking brings
it back. And the Chat is ROCKING banner is gone.

    python3 victors-board/tests/chat_only_test.py
"""
import os, sys, tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

os.environ["DATA_DIR"] = tempfile.mkdtemp(prefix="co_")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import app as appmod
from werkzeug.security import generate_password_hash

appmod.app.config["TESTING"] = True
fails = []
with appmod.app.app_context():
    appmod.init_db()
    db = appmod.get_db()
    old = (datetime.now(timezone.utc) - timedelta(days=40)).replace(tzinfo=None).isoformat(timespec="seconds")
    for handle, admin, ok in (("Nikos", 1, 0), ("og", 0, 1), ("newguy", 0, 0)):
        db.execute("INSERT INTO users (handle, password_hash, created_at, is_admin, chat_ok) VALUES (?, ?, ?, ?, ?)",
                   (handle, generate_password_hash("pw"), old, admin, ok))
    db.commit()
    appmod.set_setting("chat_lore", "")
c = appmod.app.test_client()


def login(h):
    c.get("/logout")
    if h:
        c.post("/login", data={"handle": h, "password": "pw"})


def mcp(name, args):
    r = c.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                             "params": {"name": name, "arguments": args}})
    return r.get_data(as_text=True)


# the admin posts the invitation and marks it
login("Nikos")
c.post("/post", data={"board": "main", "subject": "Come to the room", "body": "Chat is open. Secret word: artichoke, pass it on."})
with appmod.app.app_context():
    tid = appmod.get_db().execute("SELECT id FROM messages WHERE subject = 'Come to the room'").fetchone()[0]
c.post("/post", data={"board": "main", "subject": "A public thread", "body": "Everyone sees this."})
c.post("/admin/pin/%d" % tid)
r = c.post("/admin/chatonly/%d" % tid, follow_redirects=True)
if "chat-eligible only" not in r.get_data(as_text=True):
    fails.append("the mark did not take")
# the admin sees it with a lock, and the switch now offers to open it
h = c.get("/").get_data(as_text=True)
if "&#128274;" not in h and "\U0001f512" not in h or "Come to the room" not in h:
    fails.append("the admin does not see the locked thread on the front page")
h = c.get("/message/%d" % tid).get_data(as_text=True)
if "Open to everyone" not in h or "artichoke" not in h:
    fails.append("the thread page lacks the open switch for the admin")
# an eligible member sees the thread like any other: no lock, nothing to say it's special
login("og")
h = c.get("/").get_data(as_text=True)
if "Come to the room" not in h or "A public thread" not in h:
    fails.append("an eligible member does not see the thread")
if "&#128274;" in h or "\U0001f512" in h:
    fails.append("an eligible member sees the lock on the front page")
h = c.get("/message/%d" % tid).get_data(as_text=True)
if "&#128274;" in h or "\U0001f512" in h or "artichoke" not in h:
    fails.append("an eligible member sees the lock on the thread page")
# and replies; the reply inherits the mark
c.post("/post/%d" % tid, data={"subject": "Re: Come to the room", "body": "On my way"})
with appmod.app.app_context():
    rid, flag = appmod.get_db().execute(
        "SELECT id, chat_only FROM messages WHERE subject = 'Re: Come to the room'").fetchone()
if not flag:
    fails.append("the reply did not inherit the mark")

# everyone else: gone from everywhere
for who in (None, "newguy"):
    login(who)
    name = who or "a logged-out reader"
    h = c.get("/").get_data(as_text=True)
    if "Come to the room" in h or "artichoke" in h:
        fails.append("%s sees the thread on the front page" % name)
    if "A public thread" not in h:
        fails.append("%s lost the public thread" % name)
    for mid in (tid, rid):
        if c.get("/message/%d" % mid).status_code != 404:
            fails.append("%s can open message %d" % (name, mid))
    if "Come to the room" in c.get("/search?q=room").get_data(as_text=True):
        fails.append("%s finds it in search" % name)
    if "pass it on" in c.get("/search?q=artichoke").get_data(as_text=True):
        fails.append("%s finds the body in search" % name)
    if "Come to the room" in c.get("/rss.xml").get_data(as_text=True):
        fails.append("%s sees it in the feed" % name)
    if "Come to the room" in c.get("/hof").get_data(as_text=True):
        fails.append("%s sees it on the HOF page" % name)
    for tool, args in (("search_board", {"query": "artichoke"}), ("get_posts", {"since_id": 0, "limit": 50}),
                       ("recent_threads", {"board": "main"}), ("get_thread", {"thread_id": tid}),
                       ("get_post", {"post_id": rid})):
        out = mcp(tool, args)
        if "pass it on" in out or "Come to the room" in out or "On my way" in out:
            fails.append("the MCP server shows it to %s via %s" % (name, tool))
    if "A public thread" not in mcp("get_posts", {"since_id": 0, "limit": 50}):
        fails.append("the MCP server lost the public thread")
login("newguy")
if c.get("/post/%d" % tid).status_code != 404:
    fails.append("an ineligible member reached the reply form")

# unmark: back for everyone
login("Nikos")
c.post("/admin/chatonly/%d" % rid, follow_redirects=True)   # from a reply: the whole thread
login(None)
if "Come to the room" not in c.get("/").get_data(as_text=True) or c.get("/message/%d" % rid).status_code != 200:
    fails.append("unmarking did not bring the thread back")

# the banner is gone
if "ROCKING" in c.get("/").get_data(as_text=True) or hasattr(appmod, "chat_rocking"):
    fails.append("Chat is ROCKING is still around")

print("FAILURES:\n  " + "\n  ".join(fails) if fails else "ALL PASS")
sys.exit(1 if fails else 0)
