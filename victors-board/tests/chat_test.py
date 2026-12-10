"""Chat: the page carries the ease-of-use pieces (fit-to-screen, new-messages
pill, roster fold, tap-a-name, send key) and the room itself still works —
send, read, presence, the admin clear. Run from anywhere:

    python3 victors-board/tests/chat_test.py
"""
import os, sys, time, tempfile
from pathlib import Path

os.environ["DATA_DIR"] = tempfile.mkdtemp(prefix="chat_")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import app as appmod
from werkzeug.security import generate_password_hash

appmod.app.config["TESTING"] = True
fails = []
with appmod.app.app_context():
    appmod.init_db()
    appmod.set_setting("chat_min_posts", "0")   # the room, not the gate, is under test
    appmod.set_setting("chat_min_days", "0")
    db = appmod.get_db()
    for h in ("Ken", "Rich", "Nikos", "Ghost"):
        db.execute("INSERT INTO users (handle, password_hash, created_at) VALUES (?, ?, ?)",
                   (h, generate_password_hash("pw"), appmod.now_utc_iso()))
    db.commit()


def client(handle):
    c = appmod.app.test_client()
    c.post("/login", data={"handle": handle, "password": "pw"})
    return c


ken, rich = client("Ken"), client("Rich")
page = ken.get("/chat").get_data(as_text=True)

for want, why in (('id="chat-new"', "no new-messages pill"),
                  ('enterkeyhint="send"', "the phone keyboard's Enter is not a Send key"),
                  ('id="chat-online" role="button"', "the count is not a roster toggle"),
                  ('class="chat-main"', "no wrapper for the pill to sit in"),
                  ("visualViewport", "the box does not follow the keyboard"),
                  ('"chat-handle"', "names are not tappable"),
                  ('getElementById("chat-roster").addEventListener("click", tapName)',
                   "names in the room are not tappable")):
    if want not in page:
        fails.append(why)
if "65vh" in page:
    fails.append("the fixed 65vh height is still in the page")
# no explanatory copy for members
for noise in ("tap a name", "Tap a name", "swipe up", "keyboard"):
    body = page[page.index("<body"):page.index("<script")]
    if noise in body:
        fails.append("explanatory copy on the page: %r" % noise)

# the room still works
if ken.post("/chat/send", data={"text": "anyone here"}).get_json() != {"ok": True}:
    fails.append("Ken could not send")
if rich.post("/chat/send", data={"text": "Ken yes"}).get_json() != {"ok": True}:
    fails.append("Rich could not send")
rich.get("/chat/messages?since=0")   # presence comes from reading, not sending
d = ken.get("/chat/messages?since=0").get_json()
if [m["handle"] for m in d["messages"]] != ["Ken", "Rich"]:
    fails.append("messages did not come back in order: %r" % d["messages"])
if sorted(d["names"]) != ["Ken", "Rich"] or d["online"] != 2:
    fails.append("presence is off: %r" % d)
if ken.get("/chat/messages?since=%d" % d["messages"][-1]["id"]).get_json()["messages"]:
    fails.append("since= did not filter")
# nothing new: a tab that sends the answer's tag back gets a 304 with no body
r1 = ken.get("/chat/messages?since=%d" % d["messages"][-1]["id"])
tag = r1.headers.get("ETag")
if not tag or r1.headers.get("Cache-Control") != "no-store":
    fails.append("the poll answer carries no tag: %r" % dict(r1.headers))
r2 = ken.get("/chat/messages?since=%d" % d["messages"][-1]["id"], headers={"If-None-Match": tag})
if r2.status_code != 304 or r2.data:
    fails.append("an unchanged room was sent again: %d %r" % (r2.status_code, r2.data[:60]))
# the proxy in front marks the tag weak when it compresses the answer: still a match
for form in ("W/" + tag, 'W/"x", ' + tag, tag.strip('"')):
    if ken.get("/chat/messages?since=%d" % d["messages"][-1]["id"], headers={"If-None-Match": form}).status_code != 304:
        fails.append("the tag in the form %r was not recognised" % form)
if ken.get("/chat/messages?since=%d" % d["messages"][-1]["id"], headers={"If-None-Match": '"nope"'}).status_code != 200:
    fails.append("a wrong tag got a 304")
# someone arrives: the names change, so the picture is sent
client("Nikos").get("/chat/messages?since=0")
r3 = ken.get("/chat/messages?since=%d" % d["messages"][-1]["id"], headers={"If-None-Match": tag})
if r3.status_code != 200 or r3.headers.get("ETag") == tag or "Nikos" not in r3.get_json()["names"]:
    fails.append("a new face in the room did not change the answer: %d" % r3.status_code)
tag = r3.headers.get("ETag")
# a new message: sent, with a new tag; the next ask with the new tag is a 304 again
client("Nikos").post("/chat/send", data={"text": "anyone there"})   # Rich is inside his one-a-second
r4 = ken.get("/chat/messages?since=%d" % d["messages"][-1]["id"], headers={"If-None-Match": tag})
if r4.status_code != 200 or not r4.get_json()["messages"]:
    fails.append("a new message was held back by the tag: %d" % r4.status_code)
last_id = r4.get_json()["messages"][-1]["id"]
r5 = ken.get("/chat/messages?since=%d" % last_id)
r6 = ken.get("/chat/messages?since=%d" % last_id, headers={"If-None-Match": r5.headers.get("ETag")})
if r6.status_code != 304:
    fails.append("the room did not settle back to 304 after a message")
# a tweet link unfolds: the board asks X once, the answer rides along under "embeds"
asked = []
appmod.OEMBED = lambda url: (asked.append(url) or '<blockquote class="twitter-tweet"><p>Sources: search firm hired.</p>&mdash; Pete Thamel <a href="%s">Dec 7</a></blockquote>' % url)
time.sleep(1.1)   # everyone's one-a-second
client("Nikos").post("/chat/send", data={"text": "big if true https://x.com/PeteThamel/status/2129588049143021900?s=46"})
time.sleep(0.3)
d = ken.get("/chat/messages?since=0").get_json()
tid = [m["id"] for m in d["messages"] if "PeteThamel" in m["text"]][0]
if d.get("embeds", {}).get(str(tid)) != "Sources: search firm hired.\n\u2014 Pete Thamel, Dec 7":
    fails.append("the tweet did not unfold into plain text: %r" % d.get("embeds"))
# X's real shape, with a link, a line break and entities: words, author, date, no tags
plain = appmod._tweet_plain('<blockquote class="twitter-tweet"><p lang="en" dir="ltr">Sources: Michigan &amp; DeBoer are talking.<br>More: '
                            '<a href="https://t.co/abc">https://t.co/abc</a></p>&mdash; Pete Thamel (@PeteThamel) '
                            '<a href="https://twitter.com/PeteThamel/status/1?ref_src=twsrc%5Etfw">December 7, 2026</a></blockquote>')
if plain != "Sources: Michigan & DeBoer are talking.\nMore: https://t.co/abc\n\u2014 Pete Thamel (@PeteThamel), December 7, 2026":
    fails.append("the tweet's words came out wrong: %r" % plain)
if appmod._tweet_plain(None) is not None or appmod._tweet_plain("<div>nothing</div>") is not None:
    fails.append("no tweet should give nothing")
if asked != ["https://x.com/PeteThamel/status/2129588049143021900"]:   # the bare address, no tracking tail
    fails.append("X was asked wrongly: %r" % asked)
# the same tweet again, by another member: answered from memory, X not asked twice
time.sleep(1.1)
rich.post("/chat/send", data={"text": "see https://twitter.com/PeteThamel/status/2129588049143021900"})
time.sleep(0.3)
d = ken.get("/chat/messages?since=0").get_json()
if len(asked) != 1 or len(d["embeds"]) != 2:
    fails.append("a repeated tweet was fetched again, or not unfolded: %d asked, %r" % (len(asked), list(d["embeds"])))
# a link that is not a tweet, and a tweet X won't give: nothing hangs on the message
appmod.OEMBED = lambda url: (asked.append(url) or None)
time.sleep(1.1)
client("Nikos").post("/chat/send", data={"text": "https://x.com/home and https://x.com/someone/status/1"})
time.sleep(0.3)
d = ken.get("/chat/messages?since=0").get_json()
if len(d["embeds"]) != 2 or asked[-1] != "https://x.com/someone/status/1":
    fails.append("a refused tweet left a mark, or the home link was asked: %r" % asked)
# the clear takes the embeds with it
nikos_admin = client("Nikos")
with appmod.app.app_context():
    appmod.get_db().execute("UPDATE users SET is_admin = 1 WHERE handle = 'Nikos'"); appmod.get_db().commit()
nikos_admin.post("/chat/clear")
if ken.get("/chat/messages?since=0").get_json()["embeds"]:
    fails.append("the clear left embeds behind")
appmod.OEMBED = None
# the slow part (roster, votes, voice, tweets) is sent once and then only when it changes
r = ken.get("/chat/messages?since=0").get_json()
if "names" not in r or not r.get("slow"):
    fails.append("a first ask did not carry the roster and its tag: %r" % sorted(r))
r2 = ken.get("/chat/messages?since=0&have=%s" % r["slow"]).get_json()
if "names" in r2 or "polls" in r2 or "voice" in r2 or "embeds" in r2 or r2["online"] != r["online"] or r2["slow"] != r["slow"]:
    fails.append("an unchanged roster was sent again: %r" % sorted(r2))
if not r2["messages"]:
    fails.append("the lean answer lost the messages")
time.sleep(1.1)
rich.post("/chat/send", data={"text": "a new line, same room"})
r3 = ken.get("/chat/messages?since=%d&have=%s" % (r2["messages"][-1]["id"], r["slow"])).get_json()
if "names" in r3 or [m["text"] for m in r3["messages"]] != ["a new line, same room"]:
    fails.append("a new line dragged the roster along: %r" % sorted(r3))
client("Ghost").get("/chat/messages?since=0")   # a new face
r4 = ken.get("/chat/messages?since=0&have=%s" % r["slow"]).get_json()
if "Ghost" not in r4.get("names", []) or r4["slow"] == r["slow"]:
    fails.append("a new face did not bring the roster: %r" % sorted(r4))
# the parts travel apart: a new face brings the roster and nothing else
if "voice" in r4 or "polls" in r4 or "embeds" in r4 or len(r4["slow"].split(".")) != 4:
    fails.append("the roster dragged the other parts along: %r" % sorted(r4))
# a changed vote brings the votes and not the roster
time.sleep(1.1); ken.post("/chat/send", data={"text": "/poll Dickert? Yes, No"})
pr = ken.get("/chat/messages?since=0").get_json()
pid2 = [m["id"] for m in pr["messages"] if "poll" in m][-1]
rich.post("/chat/vote", data={"id": pid2, "option": 0})
r6 = ken.get("/chat/messages?since=%d&have=%s" % (pr["messages"][-1]["id"], pr["slow"])).get_json()
if "polls" not in r6 or "names" in r6 or "voice" in r6:
    fails.append("a vote did not travel alone: %r" % sorted(r6))
with appmod.CHAT_LOCK:   # leave the room as the poll tests below expect it
    for m in [m for m in appmod.CHAT_MESSAGES if m["id"] == pid2]:
        appmod.CHAT_MESSAGES.remove(m)
# a tab from the old page, holding one tag, still gets everything
r7 = ken.get("/chat/messages?since=0&have=abcdef123456").get_json()
if not all(k in r7 for k in ("names", "voice", "polls", "embeds")):
    fails.append("an old tab was left without the full picture: %r" % sorted(r7))
# ids start from the clock: a tab that lived through a restart, asking since its last id, hears the room
first = min(m["id"] for m in r7["messages"])
if first < 1_700_000_000:
    fails.append("message ids still start small: %d" % first)
if not ken.get("/chat/messages?since=16717").get_json()["messages"]:
    fails.append("a tab from before a restart would hear nothing")
# a tab out of sight asks once a minute: its member stays in the room, steady, and the roster's tag with it
with appmod.CHAT_LOCK:
    uid, (handle, t) = next((u, v) for u, v in appmod.CHAT_PRESENCE.items() if v[0] == "Ghost")
    appmod.CHAT_PRESENCE[uid] = (handle, t - 65)
r5 = ken.get("/chat/messages?since=0").get_json()
if "Ghost" not in r5["names"]:
    fails.append("a member whose tab asked a minute ago dropped out of the room")
with appmod.CHAT_LOCK:
    appmod.CHAT_PRESENCE[uid] = (handle, t - 100)
if "Ghost" in ken.get("/chat/messages?since=0").get_json()["names"]:
    fails.append("a member gone a hundred seconds is still in the room")
# the heartbeat still happened on a 304: Ken is still in the room's count
if "Ken" not in rich.get("/chat/messages?since=%d" % last_id).get_json()["names"]:
    fails.append("a 304 dropped the asker's presence")
time.sleep(1.1); ken.post("/chat/send", data={"text": "one"})
if ken.post("/chat/send", data={"text": "too fast"}).get_json().get("error") != "slow down":
    fails.append("the one-a-second limit is gone")
if appmod.app.test_client().get("/chat").status_code == 200:
    fails.append("the room is open to readers without an account")

# --- live polls: "/poll question? option, option"
P = appmod.parse_chat_poll
cases = {
    "Do we beat Iowa? Yes, No, Nobody wins": ("Do we beat Iowa?", ["Yes", "No", "Nobody wins"]),
    "Best QB: Harbaugh, Henne,  Brady": ("Best QB", ["Harbaugh", "Henne", "Brady"]),
    "Do we beat Iowa?": ("Do we beat Iowa?", ["Yes", "No"]),
    "beer run": ("beer run", ["Yes", "No"]),
    "Pick one? a, A, b": ("Pick one?", ["a", "b"]),
    "Too many? 1,2,3,4,5,6,7,8": ("Too many?", ["1", "2", "3", "4", "5", "6"]),
    "   ": None,
}
for raw, want in cases.items():
    got = P(raw)
    got = (got["q"], got["options"]) if got else None
    if got != want:
        fails.append("parse %r -> %r, wanted %r" % (raw, got, want))

import time as _t; _t.sleep(1.05)
ken.post("/chat/send", data={"text": "/poll Do we beat Iowa? Yes, No, Nobody wins"})
d = rich.get("/chat/messages?since=0").get_json()
pm = d["messages"][-1]
if pm.get("poll") != {"q": "Do we beat Iowa?", "options": ["Yes", "No", "Nobody wins"]} or pm["text"]:
    fails.append("the poll message is off: %r" % pm)
if "votes" in pm:
    fails.append("votes leaked into the message itself")
if d["polls"] != {str(pm["id"]): []}:
    fails.append("fresh poll should ride along with no votes: %r" % d["polls"])
pid = pm["id"]
rich.post("/chat/vote", data={"id": pid, "option": 0})
ken.post("/chat/vote", data={"id": pid, "option": 2})
rich.post("/chat/vote", data={"id": pid, "option": 1})          # Rich changes his mind
if ken.get("/chat/messages?since=999").get_json()["polls"] != {str(pid): [["Ken", 2], ["Rich", 1]]}:
    fails.append("votes did not tally/change: %r" % ken.get("/chat/messages?since=999").get_json()["polls"])
ken.post("/chat/vote", data={"id": pid, "option": 2})          # Ken taps his own choice: vote back
if ken.get("/chat/messages?since=999").get_json()["polls"] != {str(pid): [["Rich", 1]]}:
    fails.append("tapping your own choice did not take the vote back")
for bad in ({"id": pid, "option": 7}, {"id": pid, "option": -1}, {"id": 999, "option": 0}, {"id": pid}):
    if ken.post("/chat/vote", data=bad).get_json() != {"ok": False}:
        fails.append("bad vote accepted: %r" % bad)
_t.sleep(1.05)
rich.post("/chat/send", data={"text": "/polls are fun"})
if "poll" in rich.get("/chat/messages?since=%d" % pid).get_json()["messages"][-1]:
    fails.append("'/polls are fun' became a poll")
for want in ('"/chat/vote"', "drawVotes(d.polls", 'className = "chat-poll-opt"'):
    if want not in page:
        fails.append("the page lacks %s" % want)

print("FAILURES:\n  " + "\n  ".join(fails) if fails else "ALL PASS")
sys.exit(1 if fails else 0)
