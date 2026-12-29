"""The fifth theme, for members of a certain age: found only at /geriatric,
costs nobody else anything, and its whiteboard gets home and away right.

    python3 victors-board/tests/geriatric_test.py
"""
import os, re, sys, tempfile
from datetime import datetime, timezone
from pathlib import Path

os.environ["DATA_DIR"] = tempfile.mkdtemp(prefix="old_")
APP = Path(__file__).resolve().parents[1] / "app"
sys.path.insert(0, str(APP))
import app as appmod

appmod.app.config["TESTING"] = True
fails = []
with appmod.app.app_context():
    appmod.init_db()
c = appmod.app.test_client()

r = c.get("/geriatric"); body = r.get_data(as_text=True)
if r.status_code != 200 or "no-store" not in r.headers.get("Cache-Control", "") or '"theme", "geriatric"' not in body:
    fails.append("the switch page")
home = c.get("/").get_data(as_text=True)
if "geriatric.css" not in home or 'saved === "geriatric"' not in home:
    fails.append("the page shell does not know the theme")
for leak in ("old-sign", "WAKE UP", 'href="/geriatric"'):
    if leak in home:
        fails.append("the theme shows on an ordinary page: %r" % leak)
css = re.sub(r"/\*.*?\*/", "", (APP / "static" / "geriatric.css").read_text(), flags=re.S)
for sel in re.findall(r"([^{}]+)\{", css):
    for one in sel.split(","):
        if one.strip() not in ("", ".old") and not one.strip().startswith(':root[data-theme="geriatric"]'):
            fails.append("a rule reaches outside the theme: %r" % one.strip())

# the whiteboard's words. Now is Tuesday Dec 29, 2026, 9:29 AM in Detroit.
now = datetime(2026, 12, 29, 14, 29, tzinfo=timezone.utc)
def say(at, state="pre", home=True, plural=True, timed=True):
    g = appmod.sign_line({"team": "X", "plural": plural, "at": datetime.fromisoformat(at), "timed": timed,
                          "state": state, "home": home, "opponent": "Giants"}, now)
    return g and (g["when"], g["where"])
for args, want in (
        ((("2026-12-29T01:15+00:00"), "post"), ("PLAYED LAST NIGHT", "HOME")),
        ((("2026-12-28T18:00+00:00"), "post", False), ("PLAYED YESTERDAY", "AWAY")),
        ((("2026-12-27T18:00+00:00"), "post"), None),
        ((("2026-12-29T14:00+00:00"), "in", False), ("ARE PLAYING RIGHT NOW", "AWAY")),
        ((("2026-12-30T01:00+00:00"),), ("PLAY TODAY AT 8:00 PM", "HOME")),
        ((("2026-12-30T17:00+00:00"), "pre", True, False), ("PLAYS TOMORROW AT 12:00 PM", "HOME")),
        ((("2027-01-03T18:00+00:00"), "pre", False), ("PLAY ON SUNDAY AT 1:00 PM", "AWAY")),
        ((("2027-01-09T18:00+00:00"), "pre", None, True, False), ("PLAY ON JANUARY 9", "NEITHER"))):
    if say(*args) != want:
        fails.append("%r came out %r, wanted %r" % (args, say(*args), want))

# the route: games when ESPN answers, the date regardless
appmod.fetch_sign_games = lambda: [{"team": "THE LIONS", "plural": True, "at": datetime.now(timezone.utc), "timed": True,
                                    "state": "in", "home": False, "opponent": "Bears"}]
d = c.get("/geriatric/sign").get_json()
if d["games"] != [{"team": "THE LIONS", "when": "ARE PLAYING RIGHT NOW", "opponent": " (BEARS)", "where": "AWAY"}] or not d["day"] or len(d["year"]) != 4:
    fails.append("the whiteboard: %r" % d)
appmod.SIGN_CACHE.update(at=-1e9, games=[])
appmod.fetch_sign_games = lambda: []
if c.get("/geriatric/sign").get_json()["games"] != []:
    fails.append("no games was not taken in stride")

print("FAILURES:\n  " + "\n  ".join(fails) if fails else "ALL PASS")
sys.exit(1 if fails else 0)
