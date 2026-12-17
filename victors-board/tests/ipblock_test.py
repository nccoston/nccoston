"""An admin can shut an address out of the board: every page answers it with
one word, a logged-in admin still gets through, and "Ban & block" bans a
member and blocks every address they have posted from.

    python3 victors-board/tests/ipblock_test.py
"""
import os, sys, tempfile
from pathlib import Path

os.environ["DATA_DIR"] = tempfile.mkdtemp(prefix="ipb_")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import app as appmod
from werkzeug.security import generate_password_hash

appmod.app.config["TESTING"] = True
fails = []
PEST_HOME, SHARED, ADMIN_IP, ELSE = "203.0.113.5", "203.0.113.6", "198.51.100.1", "192.0.2.44"
with appmod.app.app_context():
    appmod.init_db()
    db = appmod.get_db()
    ids = {}
    for h, adm in (("Nikos", 1), ("Ken", 0), ("Pest", 0)):
        ids[h] = db.execute("INSERT INTO users (handle, password_hash, created_at, is_admin) VALUES (?, ?, ?, ?)",
                            (h, generate_password_hash("pw"), appmod.now_utc_iso(), adm)).lastrowid
    for h, ip in (("Pest", PEST_HOME), ("Pest", SHARED), ("Pest", PEST_HOME), ("Ken", SHARED), ("Ken", ELSE), ("Nikos", ADMIN_IP)):
        cur = db.execute("INSERT INTO messages (subject, body, author_name, user_id, created_at, board, ip_address)"
                         " VALUES ('s', '', ?, ?, ?, 'main', ?)", (h, ids[h], appmod.now_utc_iso(), ip))
        db.execute("UPDATE messages SET thread_id = id WHERE id = ?", (cur.lastrowid,))
    db.commit()


def client(ip, handle=None):
    c = appmod.app.test_client()
    c.environ_base["HTTP_CF_CONNECTING_IP"] = ip
    if handle:
        c.post("/login", data={"handle": handle, "password": "pw"})
    return c


def flashed(c):
    return c.get("/admin/users").get_data(as_text=True)


def blocked():
    with appmod.app.app_context():
        return {r[0]: r[1] for r in appmod.get_db().execute("SELECT ip, note FROM blocked_ips")}


nikos = client(ADMIN_IP, "Nikos")
if client(PEST_HOME).get("/").status_code != 200:
    fails.append("an address was shut out before anyone blocked it")

# Ban & block: the account is banned and both its addresses are blocked, with a warning about the shared one
nikos.post("/admin/users", data={"action": "block_member", "user_id": ids["Pest"]})
h = flashed(nikos)
if set(blocked()) != {PEST_HOME, SHARED} or set(blocked().values()) != {"Pest"}:
    fails.append("Ban & block did not block exactly the member's addresses: %r" % blocked())
with appmod.app.app_context():
    if not appmod.get_db().execute("SELECT is_banned FROM users WHERE id = ?", (ids["Pest"],)).fetchone()[0]:
        fails.append("Ban & block did not ban the account")
if "blocked 2 addresses" not in h or "also used by other members" not in h:
    fails.append("the admin was not told about the shared address")
if "Ken" not in h[h.find("Blocked addresses"):h.find("<h3>Members")]:
    fails.append("the list does not say who else posted from a blocked address")

# a blocked address gets the one-word page, on every kind of path
anon = client(PEST_HOME)
for path in ("/", "/message/1", "/rss", "/search?q=s", "/static/style.css", "/speech", "/1995", "/register"):
    r = anon.get(path)
    if r.status_code != 403 or "FUCK YOU" not in r.get_data(as_text=True) or r.headers.get("Cache-Control") != "no-store":
        fails.append("%s was not refused: %d" % (path, r.status_code))
r = anon.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
if r.status_code != 403:
    fails.append("the MCP server answered a blocked address: %d" % r.status_code)
if anon.get("/login").status_code != 200:
    fails.append("the login page is shut, so an admin on a blocked address could not get in")
# the banned account can't log in from there either; from anywhere else it is still banned
client(PEST_HOME).post("/login", data={"handle": "Pest", "password": "pw"})
if client(ELSE, "Pest").get("/post").status_code == 200:
    fails.append("the banned account can still post from another address")

# a member on the shared address is shut out too (as the admin was warned), until it is unblocked
ken = client(SHARED, "Ken")
if ken.get("/").status_code != 403:
    fails.append("the shared address was not blocked for another member")
nikos.post("/admin/users", data={"action": "unblock_ip", "ip": SHARED})
if ken.get("/").status_code != 200 or SHARED in blocked():
    fails.append("unblocking did not let the member back in")

# a logged-in admin always gets through, even on a blocked address
if client(PEST_HOME, "Nikos").get("/").status_code != 200:
    fails.append("an admin on a blocked address was shut out")
if client(ELSE).get("/").status_code != 200:
    fails.append("an address nobody blocked was shut out")

# adding by hand: tidied, validated, and never the admin's own address
nikos.post("/admin/users", data={"action": "block_ip", "ip": "  2001:DB8::0001 ", "note": "test"})
if "2001:db8::1" not in blocked():
    fails.append("an address typed by hand was not tidied and kept: %r" % blocked())
nikos.post("/admin/users", data={"action": "block_ip", "ip": "not an address"})
nikos.post("/admin/users", data={"action": "block_ip", "ip": ADMIN_IP})
if ADMIN_IP in blocked() or len(blocked()) != 2:
    fails.append("a bad address, or the admin's own, was blocked")
if client(ADMIN_IP).get("/").status_code != 200:
    fails.append("the admin's own address was shut out")
# members can't touch the list, and an admin can't be banned-and-blocked
member = client(ELSE, "Ken")
if member.post("/admin/users", data={"action": "block_ip", "ip": ELSE}).status_code != 403 or ELSE in blocked():
    fails.append("a member could block an address")
nikos.post("/admin/users", data={"action": "block_member", "user_id": ids["Nikos"]})
if ADMIN_IP in blocked():
    fails.append("an admin was banned and blocked")

print("FAILURES:\n  " + "\n  ".join(fails) if fails else "ALL PASS")
sys.exit(1 if fails else 0)
