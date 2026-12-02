"""The TURN relay for phones on cellular: without a key the chat page hands
out STUN alone; with one, Cloudflare's servers with credentials, fetched
once and reused, refreshed on schedule, and kept through a failed fetch.

    python3 victors-board/tests/turn_test.py
"""
import json, os, re, sys, tempfile
from pathlib import Path

os.environ["DATA_DIR"] = tempfile.mkdtemp(prefix="tn_")
os.environ["CF_REALTIME_APP_ID"] = "app"
os.environ["CF_REALTIME_TOKEN"] = "tok"
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import app as appmod
from werkzeug.security import generate_password_hash

appmod.app.config["TESTING"] = True
fails = []
with appmod.app.app_context():
    appmod.init_db()
    db = appmod.get_db()
    db.execute("INSERT INTO users (handle, password_hash, created_at, is_admin) VALUES ('Nikos', ?, ?, 1)",
               (generate_password_hash("pw"), appmod.now_utc_iso()))
    db.commit()
    appmod.set_setting("chat_min_posts", "0"); appmod.set_setting("chat_min_days", "0")
c = appmod.app.test_client()
c.post("/login", data={"handle": "Nikos", "password": "pw"})


def ice():
    h = c.get("/chat").get_data(as_text=True)
    m = re.search(r"data-ice='([^']*)'", h)
    return json.loads(m.group(1)) if m else None


# no key: STUN only
if ice() != [{"urls": "stun:stun.cloudflare.com:3478"}]:
    fails.append("without a key the page should carry STUN alone: %r" % ice())

# a key: Cloudflare's answer, fetched once
calls = []
answer = [{"urls": ["stun:stun.cloudflare.com:3478", "turn:turn.cloudflare.com:3478?transport=udp",
                    "turns:turn.cloudflare.com:5349?transport=tcp"],
           "username": "u1", "credential": "c1"}]


def fake(n):
    def f():
        calls.append(n)
        if n == "fail":
            raise RuntimeError("cloudflare down")
        return [dict(answer[0], username=n)]
    return f


appmod.TURN_KEY_ID, appmod.TURN_KEY_TOKEN = "key", "secret"
# a bad key: STUN alone, and no second try for five minutes
appmod._fetch_turn = fake("fail")
if ice() != [{"urls": "stun:stun.cloudflare.com:3478"}] or ice() != [{"urls": "stun:stun.cloudflare.com:3478"}]:
    fails.append("a failing key should leave STUN alone in place")
if calls != ["fail"]:
    fails.append("a failing key was retried on every page: %r" % calls)
appmod._turn["at"] -= 600
calls[:] = []
appmod._fetch_turn = fake("first")
got = ice()
if not got or got[0].get("username") != "first" or "turn:" not in " ".join(got[0]["urls"]):
    fails.append("the page did not carry the TURN servers: %r" % got)
ice(); ice()
if calls != ["first"]:
    fails.append("the credentials were fetched more than once: %r" % calls)
# refresh after six hours; a failed refresh keeps the last good set
appmod._turn["at"] -= appmod.TURN_REFRESH + 1
appmod._fetch_turn = fake("fail")
got = ice()
if got[0].get("username") != "first" or calls != ["first", "fail"]:
    fails.append("a failed refresh lost the last good set: %r %r" % (got[0].get("username"), calls))
appmod._turn["at"] -= 600
appmod._fetch_turn = fake("second")
if ice()[0].get("username") != "second":
    fails.append("the retry did not take the fresh set")
# the credential itself never shows up anywhere but the chat page
if "c1" in c.get("/").get_data(as_text=True):
    fails.append("a credential leaked onto the front page")

print("FAILURES:\n  " + "\n  ".join(fails) if fails else "ALL PASS")
sys.exit(1 if fails else 0)
