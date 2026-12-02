"""Cross-posting to a Discourse board: off until the environment names it;
on, an admin link sends a post as a new topic with the subject as title
and the body as Markdown plus the picture and a line back; the topic's
address is kept and shown; a second send is refused; Discourse's refusal
reaches the admin in words.

    python3 victors-board/tests/crosspost_test.py
"""
import os, sys, tempfile
from pathlib import Path

os.environ["DATA_DIR"] = tempfile.mkdtemp(prefix="cp_")
os.environ["DISCOURSE_URL"] = "https://example-board.test/"
os.environ["DISCOURSE_API_KEY"] = "k"
os.environ["DISCOURSE_API_USER"] = "nikos"
os.environ["DISCOURSE_CATEGORY"] = "7"
os.environ["DISCOURSE_TAGS"] = "intel, victors"
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import crosspost
import app as appmod
from werkzeug.security import generate_password_hash

appmod.app.config["TESTING"] = True
fails = []

# --- the Markdown
cases = [
    ("plain words\nsecond line", "plain words\nsecond line"),
    ("<b>bold</b> and <i>it</i>", "**bold** and *it*"),
    ('see <a href="https://mgoblog.com/x">this</a>', "see [this](https://mgoblog.com/x)"),
    ("bare https://youtu.be/abc123 link", "bare https://youtu.be/abc123 link"),
    ('<img src="https://i.imgur.com/a.jpg">', "![](https://i.imgur.com/a.jpg)"),
    ("<ul><li>one</li><li>two</li></ul>", "- one\n- two"),
    ("<blockquote>quoted\nmore</blockquote>after", "> quoted\n> more\n\nafter"),
    ("a &amp; b <script>alert(1)</script>", "a & b alert(1)"),
]
for src, want in cases:
    got = crosspost.to_markdown(src)
    if got != want:
        fails.append("markdown: %r -> %r, wanted %r" % (src, got, want))
for subj, want in (("Big news *", "Big news"), ("Short (nm)", "Short"), ("Plain", "Plain"), ("***", "***")):
    if crosspost.clean_title(subj) != want:
        fails.append("title %r -> %r" % (subj, crosspost.clean_title(subj)))

# --- the send, against a stand-in
sent = []


class FakeResp:
    def __init__(self, code, data):
        self.status_code, self._d, self.text = code, data, str(data)

    def json(self):
        return self._d


def fake_post(url, json=None, headers=None, timeout=None):
    sent.append((url, json, headers))
    if json["title"] == "Refuse me":
        return FakeResp(422, {"errors": ["Title is too similar to a recent topic"]})
    return FakeResp(200, {"id": 9, "topic_id": 42, "topic_slug": "the-1969-upset"})


crosspost.POST = fake_post
with appmod.app.app_context():
    appmod.init_db()
    db = appmod.get_db()
    db.execute("INSERT INTO users (handle, password_hash, created_at, is_admin) VALUES ('Nikos', ?, ?, 1)",
               (generate_password_hash("pw"), appmod.now_utc_iso()))
    db.commit()
c = appmod.app.test_client()
c.post("/login", data={"handle": "Nikos", "password": "pw"})
c.post("/post", data={"board": "main", "subject": "The 1969 upset, 57 years on *",
                      "body": "Bo's first year. <b>Nothing</b> since.", "image_url": "https://i.imgur.com/bo.jpg"})
with appmod.app.app_context():
    mid = appmod.get_db().execute("SELECT id FROM messages ORDER BY id DESC LIMIT 1").fetchone()[0]
h = c.get("/message/%d" % mid).get_data(as_text=True)
if "Send to BB90" not in h:
    fails.append("the admin link is missing")
r = c.post("/admin/crosspost/%d" % mid, follow_redirects=True)
h = r.get_data(as_text=True)
if "On BB90." not in h or 'href="https://example-board.test/t/the-1969-upset/42"' not in h or "Send to BB90" in h:
    fails.append("the send did not land or the link did not change: %r" % h[h.find("flash"):][:200])
url, payload, headers = sent[-1]
if url != "https://example-board.test/posts.json" or headers.get("Api-Key") != "k" or headers.get("Api-Username") != "nikos":
    fails.append("the request went wrong: %r %r" % (url, headers))
if payload.get("category") != 7 or payload.get("tags") != ["intel", "victors"] or payload["title"] != "The 1969 upset, 57 years on":
    fails.append("the payload is off: %r" % payload)
raw = payload["raw"]
if "**Nothing**" not in raw or "![](https://i.imgur.com/bo.jpg)" not in raw or "/message/%d" % mid in raw or "Victors" in raw:
    fails.append("the body is off: %r" % raw)
# a second send is refused
r = c.post("/admin/crosspost/%d" % mid, follow_redirects=True)
if "already on BB90" not in r.get_data(as_text=True) or len(sent) != 1:
    fails.append("a second send went")
# Discourse's refusal reaches the admin
c.post("/post", data={"board": "main", "subject": "Refuse me", "body": "x"})
with appmod.app.app_context():
    mid2 = appmod.get_db().execute("SELECT id FROM messages ORDER BY id DESC LIMIT 1").fetchone()[0]
r = c.post("/admin/crosspost/%d" % mid2, follow_redirects=True)
if "too similar" not in r.get_data(as_text=True):
    fails.append("Discourse's words did not reach the admin")
# a reader never sees the link
c.get("/logout")
if "BB90" in c.get("/message/%d" % mid).get_data(as_text=True).split("Back to the board")[0]:
    fails.append("a reader sees the cross-post controls")

# --- off without the environment
crosspost.URL = ""
if crosspost.enabled():
    fails.append("enabled with no URL")
c.post("/login", data={"handle": "Nikos", "password": "pw"})
if "Send to BB90" in c.get("/message/%d" % mid2).get_data(as_text=True):
    fails.append("the link shows with cross-posting off")

print("FAILURES:\n  " + "\n  ".join(fails) if fails else "ALL PASS")
sys.exit(1 if fails else 0)
