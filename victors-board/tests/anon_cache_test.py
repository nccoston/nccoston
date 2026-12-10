"""The front page for readers who aren't logged in is built once and handed
to everyone for a few seconds; members always get their own, fresh. A
reader who holds the page gets a 304. Off by default (no host, no cache).

    python3 victors-board/tests/anon_cache_test.py
"""
import os, sys, tempfile, threading, time
from pathlib import Path

os.environ["DATA_DIR"] = tempfile.mkdtemp(prefix="ac_")
os.environ.pop("RENDER", None); os.environ.pop("ANON_PAGE_TTL", None)
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import app as appmod
from werkzeug.security import generate_password_hash

appmod.app.config["TESTING"] = True
fails = []
builds = [0]
real = appmod._index_page


def counted(board, page):
    builds[0] += 1
    return real(board, page)


appmod._index_page = counted
with appmod.app.app_context():
    appmod.init_db()
    db = appmod.get_db()
    db.execute("INSERT INTO users (handle, password_hash, created_at) VALUES ('Ken', ?, ?)",
               (generate_password_hash("pw"), appmod.now_utc_iso()))
    db.commit()
ken = appmod.app.test_client(); ken.post("/login", data={"handle": "Ken", "password": "pw"})
ken.post("/post", data={"board": "main", "subject": "First thread", "body": "x"})
anon = lambda: appmod.app.test_client()

# off by default: every ask builds
if appmod.ANON_TTL != 0:
    fails.append("the cache is on with no host and no setting: %r" % appmod.ANON_TTL)
anon().get("/"); anon().get("/")
if builds[0] != 2:
    fails.append("with the cache off, two asks made %d builds" % builds[0])

# on: one build serves every logged-out reader for the window
appmod.ANON_TTL = 10
builds[0] = 0
r1 = anon().get("/"); r2 = anon().get("/"); r3 = anon().get("/")
if builds[0] != 1 or r1.data != r2.data or r2.data != r3.data or b"First thread" not in r1.data:
    fails.append("three logged-out asks made %d builds" % builds[0])
tag = r1.headers.get("ETag")
if not tag or r1.headers.get("Cache-Control") != "no-cache" or not r1.headers.get("Content-Type", "").startswith("text/html"):
    fails.append("the built page lacks its tag or type: %r" % dict(r1.headers))
# a reader who holds the page gets a 304, in whatever wrapping the proxy gave the tag
for form in (tag, "W/" + tag):
    r = anon().get("/", headers={"If-None-Match": form})
    if r.status_code != 304 or r.data:
        fails.append("a reader holding the page (%s) got it again: %d" % (form, r.status_code))
# a member never gets the shared page: their own handle, and no extra build for readers
builds[0] = 0
km = ken.get("/")
if b"Ken" not in km.data or builds[0] != 1 or km.headers.get("ETag"):
    fails.append("a member got the shared page")
if b"[ Ken ]" in anon().get("/").data:
    fails.append("a reader was handed a member's page")
# a new thread: the member sees it at once; readers within the window still see the built page
ken.post("/post", data={"board": "main", "subject": "Dickert hired", "body": "x"})
if b"Dickert hired" not in ken.get("/").data:
    fails.append("a member did not see the new thread at once")
if b"Dickert hired" in anon().get("/").data:
    fails.append("the window did not hold for readers")
# the window passes: the next reader gets a fresh page with a new tag, and the old tag no longer 304s
with appmod._anon_lock:
    k = ("main", 1); built, html, t = appmod._anon_pages[k]; appmod._anon_pages[k] = (built - 11, html, t)
r = anon().get("/", headers={"If-None-Match": tag})
if r.status_code != 200 or b"Dickert hired" not in r.data or r.headers.get("ETag") == tag:
    fails.append("the page did not refresh after the window: %d" % r.status_code)
# other boards and deeper pages are their own entries
anon().get("/scores"); anon().get("/?page=2")
if not {("main", 1), ("scores", 1), ("main", 2)} <= set(appmod._anon_pages):
    fails.append("boards and pages share an entry: %r" % list(appmod._anon_pages))
# a burst while a page is being rebuilt gets the last one, and only one build runs
with appmod._anon_lock:
    built, html, t = appmod._anon_pages[("main", 1)]; appmod._anon_pages[("main", 1)] = (built - 11, html, t)
gate = threading.Event(); builds[0] = 0


def slow(board, page):
    builds[0] += 1
    gate.wait(3)
    return real(board, page)


appmod._index_page = slow
out = []
ts = [threading.Thread(target=lambda: out.append(anon().get("/").status_code)) for _ in range(8)]
for t_ in ts:
    t_.start()
time.sleep(0.4)
waiting = sum(1 for t_ in ts if t_.is_alive())
gate.set()
for t_ in ts:
    t_.join()
if builds[0] != 1 or waiting != 1 or out != [200] * 8:
    fails.append("a burst during a rebuild: %d builds, %d left waiting, %r" % (builds[0], waiting, out))
# a reader with a message waiting for them (a flash) gets their own page
appmod._index_page = counted; builds[0] = 0
c = anon()
with c.session_transaction() as s:
    s["_flashes"] = [("message", "Logged out.")]
r = c.get("/")
if b"Logged out." not in r.data or builds[0] != 1 or b"Logged out." in anon().get("/").data:
    fails.append("a reader's own message was shared or lost")

print("FAILURES:\n  " + "\n  ".join(fails) if fails else "ALL PASS")
sys.exit(1 if fails else 0)
