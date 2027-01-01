"""The Album, one a year: an admin keeps a list of post numbers, the page reads each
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
text = lambda c: html.unescape(c.get("/album/2026").get_data(as_text=True))
pic = lambda c, i: c.get("/album/pic/" + names[i]).status_code

if "The Album" in anon.get("/stats").get_data(as_text=True):
    fails.append("the footer offers an album before there is one")
# before there is a list: nothing for anyone but the admin, who gets the box
if anon.get("/album/2026").status_code != 404 or ken.get("/album/2026").status_code != 404 or "<textarea" not in text(nikos):
    fails.append("an empty album")
LIST = "1 |\n\n# Sunsets\n2.3\n2 | a caption <b>\n# Family\n3 members | the kids\n4 | chat only\n5\n99\nnonsense\n"
if ken.post("/album/2026", data={"album": LIST}).status_code != 403 or anon.post("/album/2026", data={"album": LIST}).status_code != 403:
    fails.append("someone other than an admin saved the list")
if nikos.post("/album/2026", data={"album": LIST}).status_code != 302:
    fails.append("the admin could not save the list")
for _ in range(100):      # the small copies are made in the background
    if len(appmod.ALBUM_SIZES) >= 4:
        break
    time.sleep(0.05)

h = text(ken)
if h.count("<figure") != 5 or "Cover: Ken" not in h or "the kids" not in h or "<textarea" in h:
    fails.append("a member's album: %d figures" % h.count("<figure"))
if "https://i.example.com/far.jpg" not in h or "a caption &lt;b&gt;" not in ken.get("/album/2026").get_data(as_text=True):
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

# each year keeps its own address, and /album is the newest; the footer follows
go = lambda: anon.get("/album").headers.get("Location", "")
foot = lambda: html.unescape(anon.get("/stats").get_data(as_text=True)).split('<p class="footer">')[1].split("</p>")[0]
if not go().endswith("/album/2026") or 'href="/album/2026">The Album 2026</a>' not in foot():
    fails.append("/album or the footer does not lead to this year's: %r" % go())
nikos.post("/album/2027", data={"album": "# Later\n1 | next year\n"})
if not go().endswith("/album/2027") or "The Album 2027" not in foot() or "a caption" not in text(ken) or 'href="/album/2027"' not in text(ken):
    fails.append("a second year's album")
if pic(anon, 0) != 200 or anon.get("/album/2025").status_code != 404 or nikos.get("/album/2099").status_code != 404:
    fails.append("years outside the run, or pictures across years")
for want in ("Receipts", "Stats", "RSS", "Self-hosted", 'id="goblue-egg"'):
    if want not in foot():
        fails.append("the footer lost %r" % want)

# a photo kept on a picture host is copied in, without the camera's data; other hosts are left alone
import io
import requests
asked = []


class Far:
    status_code = 200

    def __init__(self, url):
        asked.append(url)
        b = io.BytesIO()
        ex = Image.Exif(); ex[0x8825] = {1: "N", 2: (34.0, 1.0, 1.0)}
        Image.new("RGB", (3000, 2000), (9, 99, 9)).save(b, "JPEG", exif=ex)
        b.seek(0)
        self.raw = type("Raw", (), {"read": lambda s, n, decode_content=False: b.read(n)})()
    raise_for_status = lambda self: None
    __enter__ = lambda self: self
    __exit__ = lambda self, *a: None


real, requests.get = requests.get, lambda url, **kw: Far(url)
FAR = "https://i.ibb.co/abc/desert.jpg"
with appmod.app.app_context():
    appmod.get_db().execute("UPDATE messages SET image_url = ? WHERE id = 1", (FAR,)); appmod.get_db().commit()
if FAR not in text(ken):
    fails.append("an outside photo is not shown while its copy is being made")
name = appmod.album_copy(FAR)
for _ in range(100):
    if name in appmod.ALBUM_SIZES and appmod.ALBUM_WARMING.acquire(blocking=False):
        appmod.ALBUM_WARMING.release()
        break
    time.sleep(0.05)
requests.get = real
h = text(ken)
if asked != [FAR] or FAR in h or "/album/pic/" + name not in h or anon.get("/album/pic/" + name).status_code != 200:
    fails.append("the outside photo was not copied in once and used: %r" % asked)
else:
    im = Image.open(appmod.UPLOAD_DIR / name)
    if im.size != (1600, 1067) or im.getexif().get_ifd(0x8825):
        fails.append("the copy is the wrong size or kept its location: %r" % (im.size,))
if "https://i.example.com/far.jpg" not in h:
    fails.append("a photo on a host we don't copy from changed")

print("FAILURES:\n  " + "\n  ".join(fails) if fails else "ALL PASS")
sys.exit(1 if fails else 0)
