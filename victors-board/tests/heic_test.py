"""HEIC uploads: an iPhone photo saved as .heic is accepted, converted to a
JPEG on the way in, shown on the post, and a broken .heic is refused with
a note rather than stored where nobody can see it.

    python3 victors-board/tests/heic_test.py
"""
import io, os, sys, tempfile
from pathlib import Path

os.environ["DATA_DIR"] = tempfile.mkdtemp(prefix="hc_")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import app as appmod
from werkzeug.security import generate_password_hash
from PIL import Image
import pillow_heif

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

if not appmod.HEIF_OK:
    fails.append("the HEIF plugin did not load")

# a real HEIC, as a phone would make one
pillow_heif.register_heif_opener()
img = Image.new("RGB", (2400, 1800), (0, 39, 76))
buf = io.BytesIO()
img.save(buf, format="HEIF", quality=80)
heic = buf.getvalue()
r = c.post("/post", data={"board": "main", "subject": "From the lot", "body": "",
                          "image_file": (io.BytesIO(heic), "IMG_4821.HEIC")},
           content_type="multipart/form-data", follow_redirects=True)
h = r.get_data(as_text=True)
with appmod.app.app_context():
    row = appmod.get_db().execute("SELECT image_url FROM messages WHERE subject = 'From the lot'").fetchone()
url = row["image_url"] if row else None
if not url or not url.endswith(".jpg"):
    fails.append("the HEIC was not stored as a JPEG: %r" % url)
else:
    stored = appmod.UPLOAD_DIR / url.rsplit("/", 1)[1]
    with Image.open(stored) as out:
        if out.format != "JPEG" or max(out.size) != 1600:
            fails.append("the stored file is %s at %s" % (out.format, out.size))
    if url not in h:
        fails.append("the post does not show the picture")
    if list(appmod.UPLOAD_DIR.glob("*.heic")) or list(appmod.UPLOAD_DIR.glob("*.HEIC")):
        fails.append("the original HEIC was left on the disk")

# a broken one is refused, not kept
r = c.post("/post", data={"board": "main", "subject": "Broken", "body": "",
                          "image_file": (io.BytesIO(b"not a photo at all"), "IMG_0001.heic")},
           content_type="multipart/form-data", follow_redirects=True)
if "couldn" not in r.get_data(as_text=True):
    fails.append("a broken HEIC was not refused with a note")
if any(p.suffix.lower() in (".heic", ".heif") for p in appmod.UPLOAD_DIR.iterdir()):
    fails.append("a broken HEIC was kept")

# the forms offer it
if ".heic" not in c.get("/post").get_data(as_text=True):
    fails.append("the post form does not accept .heic")

print("FAILURES:\n  " + "\n  ".join(fails) if fails else "ALL PASS")
sys.exit(1 if fails else 0)
