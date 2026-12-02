"""A handle on a post's page links to everything that member wrote, newest
first; the front page outline does not link handles (aliases live there);
search?by= matches the handle exactly, alias posts included; a chat-only
thread stays out for those who can't see it.

    python3 victors-board/tests/by_test.py
"""
import os, sys, tempfile
from pathlib import Path

os.environ["DATA_DIR"] = tempfile.mkdtemp(prefix="by_")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import app as appmod
from werkzeug.security import generate_password_hash

appmod.app.config["TESTING"] = True
fails = []
with appmod.app.app_context():
    appmod.init_db()
    db = appmod.get_db()
    for h, a in (("Nikos", 1), ("xcheck", 0), ("xcheckers", 0)):
        db.execute("INSERT INTO users (handle, password_hash, created_at, is_admin) VALUES (?, ?, ?, ?)",
                   (h, generate_password_hash("pw"), appmod.now_utc_iso(), a))
    db.commit()
c = appmod.app.test_client()


def login(h):
    c.get("/logout"); c.post("/login", data={"handle": h, "password": "pw"})


def mid(s):
    with appmod.app.app_context():
        return appmod.get_db().execute("SELECT id FROM messages WHERE subject = ?", (s,)).fetchone()[0]


login("xcheck")
c.post("/post", data={"board": "main", "subject": "First thought", "body": "one"})
c.post("/post", data={"board": "main", "subject": "Second thought", "body": "two"})
c.post("/post", data={"board": "main", "subject": "In costume", "body": "three", "alias": "Obitman"})
login("xcheckers")
c.post("/post", data={"board": "main", "subject": "Not the same guy", "body": "x"})
c.get("/logout")

# the post page links the handle
h = c.get("/message/%d" % mid("First thought")).get_data(as_text=True)
if 'href="/search?by=xcheck"' not in h or '<b class="poster" data-author="xcheck">xcheck</b></a>' not in h:
    fails.append("the handle on the post page is not a link: %r" % h[h.find("Posted on"):][:200])
# the front page does not
if 'href="/search?by=' in c.get("/").get_data(as_text=True):
    fails.append("the front page links handles")
# an alias post keeps the alias; the reveal (JS) carries the real handle
h = c.get("/message/%d" % mid("In costume")).get_data(as_text=True)
if 'class="poster alias"' not in h or 'href="/search?by=' in h.split("Posted on")[1][:300]:
    fails.append("an alias post's byline changed")
# search by handle: exact, newest first, alias posts included, not the lookalike
h = c.get("/search?by=xcheck").get_data(as_text=True)
if "<b>3</b> post(s) by <b>xcheck</b>" not in h:
    fails.append("search by handle did not count three: %r" % h[h.find("post(s)") - 20:][:80])
if h.find("In costume") > h.find("First thought"):
    fails.append("not newest first")
if "Not the same guy" in h:
    fails.append("a lookalike handle leaked in")
if c.get("/search?by=XCHECK").get_data(as_text=True).count('href="/message/') != 3:
    fails.append("the handle match is not case-insensitive")
# the word search still works
if "First thought" not in c.get("/search?q=thought").get_data(as_text=True):
    fails.append("the word search broke")
# a chat-only thread stays hidden from a reader
login("Nikos")
c.post("/admin/chatonly/%d" % mid("Second thought"))
c.get("/logout")
if "Second thought" in c.get("/search?by=xcheck").get_data(as_text=True):
    fails.append("a chat-only post showed in a reader's by-search")

print("FAILURES:\n  " + "\n  ".join(fails) if fails else "ALL PASS")
sys.exit(1 if fails else 0)
