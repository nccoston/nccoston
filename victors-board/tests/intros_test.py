"""The intro megathread and the fold: an admin names the thread in
settings; the sweep lists intro-looking threads from the last two weeks
and folds the ticked ones into it, each becoming a reply with its own
replies still beneath; any thread folds from its page; the megathread
itself and threads already in it refuse; without a thread set, the page
says so and nothing folds.

    python3 victors-board/tests/intros_test.py
"""
import os, re, sys, tempfile
from pathlib import Path

os.environ["DATA_DIR"] = tempfile.mkdtemp(prefix="in_")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import app as appmod
from werkzeug.security import generate_password_hash

appmod.app.config["TESTING"] = True
fails = []
with appmod.app.app_context():
    appmod.init_db()
    db = appmod.get_db()
    for h, a in (("Nikos", 1), ("newguy", 0)):
        db.execute("INSERT INTO users (handle, password_hash, created_at, is_admin) VALUES (?, ?, ?, ?)",
                   (h, generate_password_hash("pw"), appmod.now_utc_iso(), a))
    db.commit()
    appmod.set_setting("chat_lore", "")
c = appmod.app.test_client()
SETTINGS = {"site_title": "The Victors", "header_html": "", "links_html": "", "hof_threshold": "5",
            "podcast_channel_id": "", "podcast_title_filter": "", "countdown_at": "", "countdown_label": "",
            "humiliation_at": "", "humiliation_what": "", "chat_min_posts": "100", "chat_min_days": "30",
            "chat_lore": "", "action": "settings"}


def login(h):
    c.get("/logout")
    c.post("/login", data={"handle": h, "password": "pw"})


def mid(subject):
    with appmod.app.app_context():
        return appmod.get_db().execute("SELECT id FROM messages WHERE subject = ?", (subject,)).fetchone()[0]


def row(i):
    with appmod.app.app_context():
        return dict(appmod.get_db().execute("SELECT * FROM messages WHERE id = ?", (i,)).fetchone())


# intros on the board, each with a welcome, plus two that aren't intros
login("newguy")
for subj in ("Intro", "Long-time lurker, yes, an intro", "(RE)Introduction", "Salutations"):
    c.post("/post", data={"board": "main", "subject": subj, "body": "hi"})
    c.post("/post/%d" % mid(subj), data={"subject": "Welcome*", "body": ""})
for subj in ("Fire everyone *", "Introducing the new offense is a bad idea"):
    c.post("/post", data={"board": "main", "subject": subj, "body": "x"})

# no megathread set: the page says so, the sweep and the fold do nothing
login("Nikos")
h = c.get("/admin/intros").get_data(as_text=True)
if "No intro thread is set" not in h or 'name="thread_id"' in h:
    fails.append("without a thread set the page should say so and list nothing")
r = c.post("/admin/intros", data={"thread_id": [str(mid("Intro"))]}, follow_redirects=True)
if "Folded 0 threads" not in r.get_data(as_text=True) or row(mid("Intro"))["parent_id"] is not None:
    fails.append("the sweep folded with no thread set")
r = c.post("/admin/fold/%d" % mid("Intro"), follow_redirects=True)
if "No intro thread is set" not in r.get_data(as_text=True):
    fails.append("the fold did not refuse with no thread set")

# set the megathread
c.post("/post", data={"board": "main", "subject": "Introduce yourself here", "body": "Who are you?"})
mega = mid("Introduce yourself here")
c.post("/admin/pin/%d" % mega)
c.post("/admin/settings", data=dict(SETTINGS, chat_intro_id=str(mega)), follow_redirects=True)
h = c.get("/admin/intros").get_data(as_text=True)
boxes = re.findall(r'name="thread_id" value="(\d+)" checked', h)
if len(boxes) != 5 or str(mega) in boxes or "Fire everyone" in h:
    fails.append("the sweep did not list the five intro-looking threads: %r" % boxes)
keep = [b for b in boxes if int(b) != mid("Introducing the new offense is a bad idea")]
r = c.post("/admin/intros", data={"thread_id": keep}, follow_redirects=True)
if "Folded 4 threads" not in r.get_data(as_text=True):
    fails.append("the sweep did not fold four: %r" % re.findall(r"Folded[^<]*", r.get_data(as_text=True)))

# the front page is clear of them; the megathread holds them with the welcomes nested
main = c.get("/").get_data(as_text=True)
for subj in ("Intro", "Long-time lurker, yes, an intro", "(RE)Introduction", "Salutations"):
    # still on the front page, now inside the megathread's outline (the rows above check the tree)
    if (">%s</a>" % subj) not in main:
        fails.append("%r vanished from the front page" % subj)
    r_ = row(mid(subj))
    if r_["parent_id"] != mega or r_["thread_id"] != mega or r_["pinned"]:
        fails.append("%r was not folded under the megathread: %r" % (subj, {k: r_[k] for k in ("parent_id", "thread_id", "pinned")}))
if "Introducing the new offense" not in main or "Fire everyone" not in main:
    fails.append("a non-intro thread was folded")
page = c.get("/message/%d" % mega).get_data(as_text=True)
if page.count("Welcome*") != 4 or ">Salutations</a>" not in page:
    fails.append("the megathread page does not show the folded intros with their welcomes")
with appmod.app.app_context():
    w = appmod.get_db().execute("SELECT parent_id, thread_id FROM messages WHERE subject = 'Welcome*' LIMIT 1").fetchone()
if w["thread_id"] != mega or w["parent_id"] == mega:
    fails.append("a welcome lost its place under its intro")
# every old address still answers
for subj in ("Intro", "Salutations"):
    if c.get("/message/%d" % mid(subj)).status_code != 200:
        fails.append("a folded post's address broke")

# nothing left to sweep; the megathread and folded threads refuse a second fold
left = re.findall(r'name="thread_id" value="(\d+)"', c.get("/admin/intros").get_data(as_text=True))
if left != [str(mid("Introducing the new offense is a bad idea"))]:
    fails.append("the sweep should list only the unticked false match now: %r" % left)
r = c.post("/admin/fold/%d" % mega, follow_redirects=True)
if "be folded: it" not in r.get_data(as_text=True):
    fails.append("the megathread folded into itself")
r = c.post("/admin/fold/%d" % mid("Intro"), follow_redirects=True)
if "be folded: it" not in r.get_data(as_text=True):
    fails.append("an already-folded thread folded again")

# a stray folds from its own page, via a reply's id too
c.post("/post", data={"board": "main", "subject": "Wow, lots of new blood*", "body": ""})
stray = mid("Wow, lots of new blood*")
c.post("/post/%d" % stray, data={"subject": "Re: new blood", "body": "yep"})
if "Fold into intros" not in c.get("/message/%d" % stray).get_data(as_text=True):
    fails.append("the thread page lacks the fold link")
r = c.post("/admin/fold/%d" % mid("Re: new blood"), follow_redirects=True)
if "Folded into the intro thread" not in r.get_data(as_text=True) or row(stray)["parent_id"] != mega:
    fails.append("folding from a reply did not fold the thread")
if "Intros" not in c.get("/admin").get_data(as_text=True):
    fails.append("the admin nav lacks Intros")

print("FAILURES:\n  " + "\n  ".join(fails) if fails else "ALL PASS")
sys.exit(1 if fails else 0)
