"""An admin's post form carries the admin switches: pin to the top,
chat-eligible only, send to the other board. They take as the post goes
up. A member's form has none, and the fields do nothing if sent anyway.

    python3 victors-board/tests/prepost_test.py
"""
import os, sys, tempfile
from pathlib import Path

os.environ["DATA_DIR"] = tempfile.mkdtemp(prefix="pp_")
os.environ["DISCOURSE_URL"] = "https://example-board.test"
os.environ["DISCOURSE_API_KEY"] = "k"
os.environ["DISCOURSE_API_USER"] = "nikos"
os.environ["DISCOURSE_CATEGORY"] = "7"
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import app as appmod
import crosspost
from werkzeug.security import generate_password_hash

appmod.app.config["TESTING"] = True
fails = []
sent = []


class FakeResp:
    def __init__(self, code, data):
        self.status_code, self._d = code, data

    def json(self):
        return self._d

    @property
    def text(self):
        return str(self._d)


def fake_post(url, json=None, timeout=None, headers=None):
    sent.append(json)
    return FakeResp(200, {"id": 9, "topic_id": 42, "topic_slug": "it-went"})


crosspost.POST = fake_post
with appmod.app.app_context():
    appmod.init_db()
    db = appmod.get_db()
    for h, adm in (("Nikos", 1), ("Ken", 0)):
        db.execute("INSERT INTO users (handle, password_hash, created_at, is_admin) VALUES (?, ?, ?, ?)",
                   (h, generate_password_hash("pw"), appmod.now_utc_iso(), adm))
    db.commit()
    appmod.set_setting("chat_min_posts", "0"); appmod.set_setting("chat_min_days", "0")


def login(h):
    c = appmod.app.test_client()
    c.post("/login", data={"handle": h, "password": "pw"})
    return c


def newest():
    with appmod.app.app_context():
        return dict(appmod.get_db().execute("SELECT * FROM messages ORDER BY id DESC LIMIT 1").fetchone())


nikos, ken = login("Nikos"), login("Ken")

# the admin's form carries the switches; a member's does not
h = nikos.get("/post").get_data(as_text=True)
for want in ('name="pin"', 'name="chat_only"', 'name="crosspost"', 'data-extra="admin">admin'):
    if want not in h:
        fails.append("the admin's post form lacks %s" % want)
h = ken.get("/post").get_data(as_text=True)
if 'name="pin"' in h or 'data-extra="admin"' in h:
    fails.append("a member's post form carries admin switches")

# all three at once
r = nikos.post("/post", data={"board": "main", "subject": "Whitt is out", "body": "Source: me",
                              "pin": "1", "chat_only": "1", "crosspost": "1"}, follow_redirects=True)
m = newest()
if not (m["pinned"] == 1 and m["chat_only"] == 1 and m["crosspost_url"] == "https://example-board.test/t/it-went/42"):
    fails.append("the switches did not take at post time: pinned=%r chat_only=%r crosspost=%r"
                 % (m["pinned"], m["chat_only"], m["crosspost_url"]))
if len(sent) != 1 or sent[0]["title"] != "Whitt is out" or sent[0].get("category") != 7:
    fails.append("the send at post time is off: %r" % sent)
if "On BB90." not in r.get_data(as_text=True):
    fails.append("the admin was not told it went")
# a chat-only thread stays off the front page for a member who can't see chat-only threads
with appmod.app.app_context():
    appmod.get_db().execute("UPDATE users SET chat_ok = 0 WHERE handle = 'Ken'")
    appmod.get_db().commit()
    appmod.set_setting("chat_min_posts", "100")
if "Whitt is out" in ken.get("/").get_data(as_text=True):
    fails.append("the chat-only thread shows to a member outside chat")

# none ticked: a plain post, nothing sent
nikos.post("/post", data={"board": "main", "subject": "Plain", "body": "x"})
m = newest()
if m["pinned"] or m["chat_only"] or m["crosspost_url"] or len(sent) != 1:
    fails.append("an unticked form did something: %r" % m)

# a member sending the fields anyway gets a plain post
ken.post("/post", data={"board": "main", "subject": "Sneaky", "body": "x", "pin": "1", "chat_only": "1", "crosspost": "1"})
m = newest()
if m["pinned"] or m["chat_only"] or m["crosspost_url"] or len(sent) != 1:
    fails.append("a member's fields took: %r" % m)

# the other board refusing: the post still lands, the admin hears why
def refuse(url, json=None, timeout=None, headers=None):
    return FakeResp(422, {"errors": ["Title is too similar"]})
crosspost.POST = refuse
r = nikos.post("/post", data={"board": "main", "subject": "Refused", "body": "x", "crosspost": "1"}, follow_redirects=True)
m = newest()
if m["subject"] != "Refused" or m["crosspost_url"] or "too similar" not in r.get_data(as_text=True):
    fails.append("a refused send lost the post or the reason: %r" % r.get_data(as_text=True)[-300:])

print("FAILURES:\n  " + "\n  ".join(fails) if fails else "ALL PASS")
sys.exit(1 if fails else 0)
