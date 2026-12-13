"""The Poster of the Year's thank-you: end credits naming every poster on the
board, in order of appearance, with the busiest billed first and the winner
himself left out.

    python3 victors-board/tests/speech_test.py
"""
import os, sys, tempfile, json
from pathlib import Path

os.environ["DATA_DIR"] = tempfile.mkdtemp(prefix="sp_")
APP = Path(__file__).resolve().parents[1] / "app"
sys.path.insert(0, str(APP))
import app as appmod
from werkzeug.security import generate_password_hash

appmod.app.config["TESTING"] = True
fails = []
data = json.loads((APP / "speech.json").read_text())
people = [("Nikos", 0), ("Ken", 0), ("Rich", 0), ("danny", 0), ("Lurker", 0), ("Troll", 1), ("A<b>", 0)] + \
         [("extra%02d" % i, 0) for i in range(12)]
with appmod.app.app_context():
    appmod.init_db()
    db = appmod.get_db()
    ids = {}
    for h, ban in people:
        cur = db.execute("INSERT INTO users (handle, password_hash, created_at, is_banned) VALUES (?, ?, ?, ?)",
                         (h, generate_password_hash("pw"), appmod.now_utc_iso(), ban))
        ids[h] = cur.lastrowid

    def post(h, when, n=1):
        for i in range(n):
            db.execute("INSERT INTO messages (subject, body, author_name, user_id, created_at, board)"
                       " VALUES ('s', '', ?, ?, ?, 'main')", (h, ids[h], "2026-%s:%02d+00:00" % (when, i)))
    post("danny", "08-03T10:00", 2)        # first to appear
    post("Rich", "08-04T10:00", 40)        # the busiest
    post("Ken", "08-05T10:00", 3)
    post("Nikos", "08-05T11:00", 50)       # the winner: not in his own credits
    post("Troll", "08-06T10:00", 9)        # banned
    post("A<b>", "08-07T10:00", 1)
    for i in range(12):
        post("extra%02d" % i, "09-%02dT10:00" % (i + 1), 5 + i)
    db.commit()
appmod.SPEECH_CAST["at"] = -1e9

c = appmod.app.test_client()
r = c.get("/speech")
h = r.get_data(as_text=True)
if r.status_code != 200 or data["title"][0] not in h or "noindex" not in h:
    fails.append("the page: %d" % r.status_code)
stars, cast = h[h.find("<h2>Starring"):h.find("<h2>The cast")], h[h.find("<h2>The cast"):h.find('class="small"')]
if not stars or not cast:
    fails.append("no Starring or no cast section")

# billed: the ten busiest, busiest first, with their counts; nobody twice
if not stars.find("<b>Rich</b>") < stars.find("<b>extra11</b>") < stars.find("<b>extra10</b>") or "40 posts" not in stars:
    fails.append("the billing is not by posts, busiest first")
if stars.count('class="star"') != int(data["starring"]):
    fails.append("billed %d, not %s" % (stars.count('class="star"'), data["starring"]))
if "<span>Rich</span>" in cast or "<span>extra11</span>" in cast:
    fails.append("a billed name is in the cast again")
# the cast: everyone else who posted, in order of first post
for want in ("<span>danny</span>", "<span>Ken</span>", "<span>extra00</span>"):
    if want not in cast:
        fails.append("%s is missing from the cast" % want)
if not cast.find("<span>danny</span>") < cast.find("<span>Ken</span>") < cast.find("<span>extra00</span>"):
    fails.append("the cast is not in order of appearance")
# not the winner, not the banned, not someone who never posted; a handle is text
for out in ("Troll", "Lurker"):
    if out in h:
        fails.append("%s is in the credits" % out)
if "<span>Nikos</span>" in cast or "<b>Nikos</b>" in stars:
    fails.append("the winner is in his own cast")
if "A&lt;b&gt;" not in cast or "<span>A<b></span>" in cast:
    fails.append("a handle was not shown as text")
# the jokes and the way out
for role, who in data["top"] + data["after"] + [data["fart"]]:
    if role not in h or who.replace("$", "$") not in h:
        fails.append("a credit is missing: %s / %s" % (role, who))
if data["small"] not in h or 'id="fart-line"' not in h or "fart.mp3" not in h or "back to the board" not in h:
    fails.append("the small print, the last credit's sound, or the way back is missing")
# nothing on the board points at it
if "/speech" in c.get("/").get_data(as_text=True):
    fails.append("the board links to the speech")

print("FAILURES:\n  " + "\n  ".join(fails) if fails else "ALL PASS")
sys.exit(1 if fails else 0)
