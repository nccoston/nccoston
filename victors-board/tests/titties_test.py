"""The titties board: birds, every one with a photo on disk and its credit
on the page, behind a gate, and linked from nowhere.

    python3 victors-board/tests/titties_test.py
"""
import html, json, os, sys, tempfile
from pathlib import Path

os.environ["DATA_DIR"] = tempfile.mkdtemp(prefix="tit_")
APP = Path(__file__).resolve().parents[1] / "app"
sys.path.insert(0, str(APP))
import app as appmod

appmod.app.config["TESTING"] = True
fails = []
with appmod.app.app_context():
    appmod.init_db()
c = appmod.app.test_client()
birds = json.loads((APP / "birds.json").read_text())
r = c.get("/titties")
page = html.unescape(r.get_data(as_text=True))
if r.status_code != 200 or "<title>Bird guide</title>" not in page or "noindex" not in page:
    fails.append("the page: %d" % r.status_code)
if 'id="tits" hidden' not in page or page.count("Show me the titties</button>") != 2:
    fails.append("the birds are not behind the gate")
if len(birds) < 5 or page.count('<figure class="tit">') != len(birds):
    fails.append("not every bird is on the page")
for b in birds:
    img = c.get("/static/birds/%s.jpg" % b["file"])
    if img.status_code != 200 or img.data[:2] != b"\xff\xd8" or len(img.data) > 120_000:
        fails.append("%s: the photo is missing or heavy (%d, %d bytes)" % (b["name"], img.status_code, len(img.data)))
    if b["lic"] not in ("CC BY 4.0", "CC0") or b["by"] not in page or b["url"] not in page or b["says"] not in page:
        fails.append("%s: the caption or credit is missing" % b["name"])
if "/titties" in c.get("/").get_data(as_text=True):
    fails.append("the board links to it")

print("FAILURES:\n  " + "\n  ".join(fails) if fails else "ALL PASS")
sys.exit(1 if fails else 0)
