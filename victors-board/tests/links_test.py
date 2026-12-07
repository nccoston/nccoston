"""The Links page: the must-know list, each site called for its logo, its
description and its newest post, fetched in the background and cached;
the logo is saved on the board's disk and served from there; a site that
is down shows its name alone; the header row reads Links.

    python3 victors-board/tests/links_test.py
"""
import os, sys, tempfile, time
from pathlib import Path

os.environ["DATA_DIR"] = tempfile.mkdtemp(prefix="lk_")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import links
import app as appmod

appmod.app.config["TESTING"] = True
fails = []
calls = []
PNG = b"\x89PNG\r\n\x1a\n" + b"\0" * 40

PAGE = {
    "https://www.mgoblog.com": '''<html><head><title>mgoblog</title>
      <meta property="og:site_name" content="MGoBlog"><meta name="description" content="Michigan football, basketball, hockey and the lonely Wolverine.">
      <link rel="icon" href="/favicon.png" sizes="32x32"><link rel="apple-touch-icon" href="/touch-180.png" sizes="180x180">
      <link rel="alternate" type="application/rss+xml" href="/rss.xml"></head><body></body></html>''',
    "https://www.mgoblog.com/rss.xml": '''<rss><channel><item><title>Unverified Voracity Calls It A Season</title>
      <link>https://www.mgoblog.com/content/uv-season</link><pubDate>Sun, 06 Dec 2026 14:00:00 GMT</pubDate></item>
      <item><title>older</title><link>x</link></item></channel></rss>''',
    "https://umhoops.com": '''<html><head><title>UM Hoops</title><meta property="og:description" content="Michigan basketball coverage.">
      <link rel="alternate" type="application/atom+xml" href="https://umhoops.com/feed/atom/"></head></html>''',
    "https://umhoops.com/feed/": '''<feed xmlns="http://www.w3.org/2005/Atom"><entry><title>Five takeaways from the Duke game</title>
      <link href="https://umhoops.com/duke"/><updated>2026-12-05T20:00:00Z</updated></entry></feed>''',
    "https://collegefootballdata.com/": '''<html><head><title>CollegeFootballData.com</title>
      <meta name="description" content="Free and open college football data since 2018."></head></html>''',
    "https://247sports.com/college/michigan/": '''<html><head><title>Michigan Wolverines</title><meta property="og:description" content="Michigan football recruiting."></head></html>''',
    "https://www.on3.com/teams/michigan-wolverines/": '''<html><head><title>Michigan Wolverines - On3</title></head></html>''',
}


def fake(url):
    calls.append(url)
    if url.startswith("https://bluebyninety.com"):
        raise RuntimeError("connection refused")   # members only, and down for us
    if url in PAGE:
        return 200, PAGE[url], url
    return 404, "", url


def fake_bytes(url):
    calls.append(url)
    if url.endswith("/touch-180.png") or (url.endswith("/favicon.ico") and "umhoops" not in url):
        return 200, PNG, "image/png"
    if "google.com/s2/favicons" in url and "umhoops" not in url:
        return 200, PNG, "image/png"
    return 404, b"", "text/html"


links.FETCH = fake
links.FETCH_BYTES = fake_bytes
with appmod.app.app_context():
    appmod.init_db()
c = appmod.app.test_client()

# the header row reads Links, pointing at the page
h = c.get("/").get_data(as_text=True)
if 'href="/links">Links</a>' not in h or "mgoblog.com" in h:
    fails.append("the header row does not read Links: %r" % h[h.find("links-row"):][:160])

# first load: the names at once, the live bits come in behind; no pablum
h = c.get("/links").get_data(as_text=True)
for want in ("MGoBlog", "UMHoops", "Blue by Ninety", "Michigan Insider", "247Sports", "The Fort", "On3",
             "CollegeFootballData", "Bill Radjewski", "New on the list",
             "bsky.app/profile/collegefootballdata.com", "x.com/cfb_data", "fonts.googleapis.com/css2?family=Oswald"):
    if want not in h:
        fails.append("the page lacks %s" % want)
for noise in ("The daily", "Nobody covers", "The sites and the people"):
    if noise in h:
        fails.append("pablum on the page: %s" % noise)
# the new one leads
if h.find("CollegeFootballData") > h.find("MGoBlog"):
    fails.append("the new site does not lead")
# wait for the background fetch
for _ in range(50):
    if links._thread[0] is not None and not links._thread[0].is_alive():
        break
    time.sleep(0.1)
h = c.get("/links").get_data(as_text=True)
for want in ("Michigan football, basketball, hockey", "Unverified Voracity Calls It A Season", "Dec 6",
             "https://www.mgoblog.com/content/uv-season", "Michigan basketball coverage.",
             "Five takeaways from the Duke game", "Dec 5", "Free and open college football data since 2018.",
             "/links/logo/mgoblog.png"):
    if want not in h:
        fails.append("after the fetch the page lacks %s" % want)
# the logo is the biggest icon the site announced, saved on the board's disk and served from there
if "https://www.mgoblog.com/touch-180.png" not in calls or "https://www.mgoblog.com/favicon.png" in calls:
    fails.append("the touch icon was not the one chosen: %r" % [u for u in calls if "mgoblog" in u])
r = c.get("/links/logo/mgoblog.png")
if r.status_code != 200 or r.data != PNG or "max-age=86400" not in r.headers.get("Cache-Control", ""):
    fails.append("the saved logo is not served: %d" % r.status_code)
# a site with no icon falls back to /favicon.ico
if "https://collegefootballdata.com/favicon.ico" not in calls:
    fails.append("no favicon.ico fallback")
if "/links/logo/collegefootballdata" not in h:
    fails.append("the favicon.ico fallback was not saved")
# a site whose own icon 404s, and a site that refuses the page altogether, get their
# mark from the favicon service; only when that fails too does the initial show
if "https://www.google.com/s2/favicons?sz=128&domain=umhoops.com" not in calls \
        or "https://www.google.com/s2/favicons?sz=128&domain=bluebyninety.com" not in calls:
    fails.append("the favicon service was not asked for the sites that gave no icon: %r" % [u for u in calls if "google" in u])
if "/links/logo/blue-by-ninety.png" not in h:
    fails.append("the site that refused its page has no logo from the favicon service")
if 'class="mono">U</span>' not in h:
    fails.append("a site with no logo anywhere does not show its initial")
# the board asks like a browser, and names its explicit feed
if "Mozilla/5.0" not in links.UA or "https://umhoops.com/feed/" not in calls:
    fails.append("browser UA or the named feed is missing")
# the site that is down keeps its card, name and handles alone
if "Blue by Ninety" not in h or "x.com/bluebyninety" not in h:
    fails.append("the site that is down lost its card")
# a line written in the list beats the one a site says of itself
import json
data = json.loads(links.LINKS_FILE.read_text())
data["sites"][0]["says"] = "Our own line for the first site."
saved = links.LINKS_FILE.read_text()
links.LINKS_FILE.write_text(json.dumps(data))
try:
    h2 = c.get("/links").get_data(as_text=True)
finally:
    links.LINKS_FILE.write_text(saved)
if "Our own line for the first site." not in h2 or "Michigan football, basketball, hockey" in h2:
    fails.append("a line in the list did not beat the site's own")
# fetched once, then cached: another load does not call the sites again
n = len(calls)
c.get("/links"); c.get("/links")
if len(calls) != n:
    fails.append("the sites were called again on a page load: %d -> %d" % (n, len(calls)))
# a logo named outright in the list wins over the site's icon
links._cache.clear()
site = dict(links.load()[0], logo="https://cdn.example.test/mark.png")
links.FETCH_BYTES = lambda u: (calls.append(u) or (200, PNG, "image/png"))
links.fetch_site(site)
if "https://cdn.example.test/mark.png" not in calls:
    fails.append("a named logo was not used")
# stale after the TTL: a load kicks a refresh, and the page still answers at once
links.TTL = 0
t0 = time.time()
c.get("/links")
if time.time() - t0 > 0.5:
    fails.append("a stale page waited on the sites")
for _ in range(50):
    if not links._thread[0].is_alive():
        break
    time.sleep(0.1)
links.TTL = 30 * 60
down = links._cache.get("https://bluebyninety.com")
if not down or down["meta"]["ok"]:
    fails.append("the down site's failure was not recorded")

print("FAILURES:\n  " + "\n  ".join(fails) if fails else "ALL PASS")
sys.exit(1 if fails else 0)
