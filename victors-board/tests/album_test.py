"""The Album: an admin keeps a list of post numbers, the page reads each
picture from its post, and photos marked "members" are for members.

    python3 victors-board/tests/album_test.py
"""
import html, os, sys, tempfile, time
from pathlib import Path

os.environ["DATA_DIR"] = tempfile.mkdtemp(prefix="alb_")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import app as appmod
from PIL import Image
from werkzeug.security import generate_password_hash

appmod.app.config["TESTING"] = True
fails = []
names = ["%016x.jpg" % i for i in range(1, 7)]
appmod.UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
for i, n in enumerate(names):
    Image.new("RGB", (1600, 1200) if i % 2 == 0 else (900, 1600), (40 * i, 90, 120)).save(appmod.UPLOAD_DIR / n)
up = lambda i: "/uploads/" + names[i]
with appmod.app.app_context():
    appmod.init_db()
    db = appmod.get_db()
    uid = {}
    for h, adm in (("Nikos", 1), ("Ken", 0)):
        uid[h] = db.execute("INSERT INTO users (handle, password_hash, created_at, is_admin) VALUES (?, ?, ?, ?)",
                            (h, generate_password_hash("pw"), appmod.now_utc_iso(), adm)).lastrowid

    def post(mid, body, image, chat=0):
        db.execute("INSERT INTO messages (id, thread_id, subject, body, image_url, author_name, user_id, created_at, board, chat_only)"
                   " VALUES (?, ?, 'pic', ?, ?, 'Ken', ?, ?, 'main', ?)", (mid, mid, body, image, uid["Ken"], appmod.now_utc_iso(), chat))
    post(1, "", up(0))
    post(2, "two: https://the-victors-board.onrender.com%s\nhttps://example.com/page https://i.example.com/far.jpg" % up(1), up(2))
    post(3, "", up(3))
    post(4, "", up(4), chat=1)
    post(5, "no picture here", None)
    db.commit()


def client(h=None):
    c = appmod.app.test_client()
    if h:
        c.post("/login", data={"handle": h, "password": "pw"})
    return c


nikos, ken, anon = client("Nikos"), client("Ken"), client()
text = lambda c: html.unescape(c.get("/album").get_data(as_text=True))
pic = lambda c, i: c.get("/album/pic/" + names[i]).status_code

# before there is a list: nothing for anyone but the admin, who gets the box
if anon.get("/album").status_code != 404 or ken.get("/album").status_code != 404 or "<textarea" not in text(nikos):
    fails.append("an empty album")
LIST = "1 |\n\n# Sunsets\n2.3\n2 | a caption <b>\n# Family\n3 members | the kids\n4 | chat only\n5\n99\nnonsense\n"
if ken.post("/album", data={"album": LIST}).status_code != 403 or anon.post("/album", data={"album": LIST}).status_code != 403:
    fails.append("someone other than an admin saved the list")
if nikos.post("/album", data={"album": LIST}).status_code != 302:
    fails.append("the admin could not save the list")
for _ in range(100):      # the small copies are made in the background
    if len(appmod.ALBUM_SIZES) >= 4:
        break
    time.sleep(0.05)

h = text(ken)
if h.count("<figure") != 5 or "Cover: Ken" not in h or "the kids" not in h or "<textarea" in h:
    fails.append("a member's album: %d figures" % h.count("<figure"))
if "https://i.example.com/far.jpg" not in h or "a caption &lt;b&gt;" not in ken.get("/album").get_data(as_text=True):
    fails.append("a picture hosted elsewhere, or a caption's markup, came out wrong")
if 'width="760" height="570"' not in h or h.count('class="lead"') != 1 or h.count("?size=big") != 2:
    fails.append("the small copies' sizes are not on the page")
if h.count("</b> a caption") != 1:
    fails.append("a caption is repeated under every picture of its post")
a = text(anon)
if "the kids" in a or a.count("<figure") != 4 or "for 1 more with members" not in a or "<textarea" in a:
    fails.append("a logged-out visitor's album")
n = text(nikos)
for bad in ("4", "5", "99", "nonsense"):
    if bad not in n.split("couldn't find:")[1].split("</p>")[0]:
        fails.append("the admin is not told about %r" % bad)

# the pictures themselves keep the same rule, and only the album's are served
if pic(anon, 0) != 200 or pic(anon, 3) != 404 or pic(ken, 3) != 200:
    fails.append("who may fetch a picture: %r" % [pic(anon, 0), pic(anon, 3), pic(ken, 3)])
if pic(nikos, 4) != 404 or pic(nikos, 5) != 404 or nikos.get("/album/pic/..%2f..%2fboard.db").status_code != 404:
    fails.append("something outside the album was served")
r = ken.get("/album/pic/" + names[3])
if r.headers["Content-Type"] != "image/webp" or "private" not in r.headers["Cache-Control"] or len(r.data) > 100_000:
    fails.append("a members' picture may be kept by shared caches, or isn't small")

# a post taken down takes its photo with it
with appmod.app.app_context():
    appmod.get_db().execute("DELETE FROM messages WHERE id = 3"); appmod.get_db().commit()
appmod.ALBUM_SEEN["at"] = -1e9
if "the kids" in text(ken) or pic(ken, 3) != 404:
    fails.append("a deleted post's photo is still in the album")
if 'href="/album"' in anon.get("/").get_data(as_text=True):
    fails.append("the board links to it")

print("FAILURES:\n  " + "\n  ".join(fails) if fails else "ALL PASS")
sys.exit(1 if fails else 0)
