"""The fourth theme, the board as a free home page of 1995, costs nobody
anything until they find /1995: no markup, no files, on anyone else's page.

    python3 victors-board/tests/y1995_test.py
"""
import os, re, sys, tempfile
from pathlib import Path

os.environ["DATA_DIR"] = tempfile.mkdtemp(prefix="y95_")
APP = Path(__file__).resolve().parents[1] / "app"
sys.path.insert(0, str(APP))
import app as appmod

appmod.app.config["TESTING"] = True
fails = []
with appmod.app.app_context():
    appmod.init_db()
c = appmod.app.test_client()

# the switch: a page that flips the browser's theme and goes home, never cached
r = c.get("/1995")
body = r.get_data(as_text=True)
if r.status_code != 200 or "no-store" not in r.headers.get("Cache-Control", ""):
    fails.append("the switch page: %d %r" % (r.status_code, r.headers.get("Cache-Control")))
for need in ('"theme", "1995"', "theme_before", 'location.replace("/")'):
    if need not in body:
        fails.append("the switch page lacks %r" % need)

# an ordinary page carries the loader and nothing else of the theme
home = c.get("/").get_data(as_text=True)
if 'saved === "1995"' not in home or "1995.css" not in home or "1995.js" not in home:
    fails.append("the page shell does not know the theme")
for leak in ("y95", "<marquee", "1995-dance.gif", "UNDER CONSTRUCTION"):
    if leak in home:
        fails.append("the theme's furniture is on everyone's page: %r" % leak)
loader = home[home.find("// the fourth theme"):]
loader = loader[:loader.find("</script>")]
if not 0 < len(loader) < 500:
    fails.append("the loader weighs %d bytes on every page" % len(loader))

# its files are there, and the picture is small
for name, kind, cap in (("1995.css", "text/css", 12_000), ("1995.js", "javascript", 6_000),
                        ("1995-dance.gif", "image/gif", 450_000)):
    r = c.get("/static/" + name)
    if r.status_code != 200 or kind not in r.headers.get("Content-Type", "") or len(r.data) > cap:
        fails.append("%s: %d %s %d bytes" % (name, r.status_code, r.headers.get("Content-Type"), len(r.data)))

# every rule is tied to the theme, so Light or Dark in Settings switches it all off
css = re.sub(r"/\*.*?\*/", "", (APP / "static" / "1995.css").read_text(), flags=re.S)
css = re.sub(r"@keyframes[^{]*\{(?:[^{}]*\{[^{}]*\})*[^{}]*\}", "", css)
css = re.sub(r"@media[^{]*\{", "", css)
for sel in re.findall(r"([^{}]+)\{", css):
    for one in sel.split(","):
        one = one.strip()
        if one and one != ".y95" and not one.startswith(':root[data-theme="1995"]'):
            fails.append("a rule reaches outside the theme: %r" % one)
if ".y95 { display: none; }" not in css:
    fails.append("the furniture is not hidden by default")

print("FAILURES:\n  " + "\n  ".join(fails) if fails else "ALL PASS")
sys.exit(1 if fails else 0)
