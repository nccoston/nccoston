"""The room keeps hours: an admin opens it for a stretch or for good, it
shuts itself when the stretch is up, and shut means gone. Members see the
Chat link only while it's open; admins can always walk in.

    python3 victors-board/tests/chat_hours_test.py
"""
import os, sys, tempfile, time
from datetime import datetime, timedelta, timezone
from pathlib import Path

os.environ["DATA_DIR"] = tempfile.mkdtemp(prefix="ch_")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import app as appmod
from werkzeug.security import generate_password_hash

appmod.app.config["TESTING"] = True
fails = []
with appmod.app.app_context():
    appmod.init_db()
    db = appmod.get_db()
    for h, adm in (("Nikos", 1), ("Ken", 0)):
        db.execute("INSERT INTO users (handle, password_hash, created_at, is_admin) VALUES (?, ?, ?, ?)",
                   (h, generate_password_hash("pw"), appmod.now_utc_iso(), adm))
    db.commit()
    appmod.set_setting("chat_min_posts", "0"); appmod.set_setting("chat_min_days", "0")


def client(h=None):
    c = appmod.app.test_client()
    if h:
        c.post("/login", data={"handle": h, "password": "pw"})
    return c


def setting(v):
    with appmod.app.app_context():
        appmod.set_setting("chat_open_until", v); appmod.get_db().commit()


nikos, ken = client("Nikos"), client("Ken")
row = lambda c: (lambda h: h[h.find("links-row"):h.find("links-row") + 700])(c.get("/").get_data(as_text=True))

# as shipped the room is always open, exactly as before
if ken.get("/chat").status_code != 200 or ">Chat</a>" not in row(ken) or "till" in row(ken) or ">Chat</a>" not in row(client()):
    fails.append("the room is not open by default")
ken.post("/chat/send", data={"text": "we got our guy"})
if not ken.get("/chat/messages?since=0").get_json()["messages"]:
    fails.append("no line in the open room")
h = nikos.get("/chat").get_data(as_text=True)
if 'id="chat-hours"' not in h or "always open" not in h or 'data-hours="0">close' not in h:
    fails.append("the admin has no hours control in the room")
if 'id="chat-hours"' in ken.get("/chat").get_data(as_text=True):
    fails.append("a member sees the hours control")

# a member can't set the hours
if ken.post("/admin/chat/hours", data={"hours": "0"}).status_code not in (302, 403):
    fails.append("a member set the hours")
if ken.get("/chat").status_code != 200:
    fails.append("a member shut the room")

# the admin shuts it: the room is wiped, members get the closed page, their tabs are told, the link goes
r = nikos.post("/admin/chat/hours", data={"hours": "0"})
if r.get_json() != {"ok": True, "until": None}:
    fails.append("closing answered oddly: %r" % r.get_json())
r = ken.get("/chat")
if r.status_code != 403 or "Chat is closed." not in r.get_data(as_text=True) or "The room opens after" in r.get_data(as_text=True):
    fails.append("a member did not get the closed page: %d" % r.status_code)
r = ken.get("/chat/messages?since=0")
if r.status_code != 403 or r.get_json() != {"closed": True}:
    fails.append("a member's tab was not told the room shut: %d %r" % (r.status_code, r.get_data(as_text=True)[:80]))
if ken.post("/chat/send", data={"text": "hello?"}).status_code != 403:
    fails.append("a member could post in the shut room")
if ">Chat</a>" in row(ken) or ">Chat</a>" in row(client()):
    fails.append("the Chat link still shows to members with the room shut")
if ">Chat</a>" not in row(nikos) or "closed" not in row(nikos):
    fails.append("the admin lost the way in, or isn't told it's closed")
# the admin walks in to an empty room and can open it
r = nikos.get("/chat")
if r.status_code != 200 or "closed:" not in r.get_data(as_text=True):
    fails.append("the admin can't walk in to the shut room")
if any(not m.get("sys") for m in nikos.get("/chat/messages?since=0").get_json()["messages"]):
    fails.append("shutting the room did not wipe it")

# open for three hours: members are in, the link says till when
before = datetime.now(timezone.utc)
r = nikos.post("/admin/chat/hours", data={"hours": "3"}).get_json()
with appmod.app.app_context():
    until = datetime.fromisoformat(appmod.get_setting("chat_open_until")).replace(tzinfo=timezone.utc)
if not r["ok"] or not r["until"] or abs((until - before) - timedelta(hours=3)) > timedelta(seconds=5):
    fails.append("three hours came out as %r (%s)" % (r, until - before))
if ken.get("/chat").status_code != 200 or ("till " + r["until"]) not in row(ken):
    fails.append("members are not in, or the link doesn't say till when: %r" % row(ken)[-300:])
if ("open till " + r["until"]) not in nikos.get("/chat").get_data(as_text=True):
    fails.append("the room doesn't tell the admin when it shuts")
time.sleep(1.1); ken.post("/chat/send", data={"text": "basketball search when"})
# the stretch runs out: shut on its own, wiped, link gone
setting((datetime.now(timezone.utc) - timedelta(seconds=5)).replace(tzinfo=None).isoformat(timespec="seconds"))
r = ken.get("/chat/messages?since=0")
if r.status_code != 403 or r.get_json() != {"closed": True} or ">Chat</a>" in row(ken):
    fails.append("the room did not shut when its hours ran out")
if any(not m.get("sys") for m in nikos.get("/chat/messages?since=0").get_json()["messages"]):
    fails.append("the room was not wiped when its hours ran out")
# open for good again
nikos.post("/admin/chat/hours", data={"hours": "always"})
if ken.get("/chat").status_code != 200 or "till" in row(ken):
    fails.append("always did not open it for good")
# nonsense is refused
for bad in ("", "-1", "500", "soon"):
    if nikos.post("/admin/chat/hours", data={"hours": bad}).status_code != 400:
        fails.append("hours=%r was accepted" % bad)
if ken.get("/chat").status_code != 200:
    fails.append("a refused value changed the room")

print("FAILURES:\n  " + "\n  ".join(fails) if fails else "ALL PASS")
sys.exit(1 if fails else 0)
