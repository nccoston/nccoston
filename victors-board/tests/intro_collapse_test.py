"""The intro megathread is one line on the front page: its root with a
reply count, none of the intros or welcomes under it. Other threads keep
their full outline, and the megathread's own page shows everything.

    python3 victors-board/tests/intro_collapse_test.py
"""
import os, re, sys, tempfile
from pathlib import Path

os.environ["DATA_DIR"] = tempfile.mkdtemp(prefix="ic_")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import app as appmod
from werkzeug.security import generate_password_hash

appmod.app.config["TESTING"] = True
fails = []
with appmod.app.app_context():
    appmod.init_db()
    db = appmod.get_db()
    db.execute("INSERT INTO users (handle, password_hash, created_at, is_admin) VALUES ('Nikos', ?, ?, 1)",
               (generate_password_hash("pw"), appmod.now_utc_iso()))
    db.commit()
c = appmod.app.test_client()
c.post("/login", data={"handle": "Nikos", "password": "pw"})


def mid(s):
    with appmod.app.app_context():
        return appmod.get_db().execute("SELECT id FROM messages WHERE subject = ?", (s,)).fetchone()[0]


c.post("/post", data={"board": "main", "subject": "Intros go here", "body": "Reply here."})
mega = mid("Intros go here")
for i in range(3):
    c.post("/post/%d" % mega, data={"subject": "Intro %d" % i, "body": "hi"})
    c.post("/post/%d" % mid("Intro %d" % i), data={"subject": "Welcome %d*" % i, "body": ""})
c.post("/post", data={"board": "main", "subject": "A normal thread", "body": "x"})
c.post("/post/%d" % mid("A normal thread"), data={"subject": "Re: A normal thread", "body": "y"})

# before the setting: the megathread is just a thread, fully drawn
home = c.get("/").get_data(as_text=True)
if "Intro 1" not in home or "Welcome 1*" not in home:
    fails.append("without the setting the thread should draw in full")

with appmod.app.app_context():
    appmod.set_setting("chat_intro_id", str(mega))
home = c.get("/").get_data(as_text=True)
if "Intros go here" not in home or "[6 replies]" not in home:
    fails.append("the megathread is not one line with its count: %r" % re.findall(r"\[\d+ repl[^\]]*\]", home))
for s in ("Intro 1", "Welcome 1*"):
    if s in home:
        fails.append("%r still draws on the front page" % s)
if "Re: A normal thread" not in home:
    fails.append("a normal thread lost its outline")
page = c.get("/message/%d" % mega).get_data(as_text=True)
if "Intro 1" not in page or "Welcome 1*" not in page:
    fails.append("the megathread's own page does not show everything")

print("FAILURES:\n  " + "\n  ".join(fails) if fails else "ALL PASS")
sys.exit(1 if fails else 0)
