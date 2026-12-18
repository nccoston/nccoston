"""MGoClean headlines: MGoBlog's latest posts as a Victors-board list.

Reads MGoBlog's public RSS feed (the one its own pages advertise for feed
readers), at most once every ten minutes, and shows each post's title, author,
time and first line, linking to the post on mgoblog.com. Nothing else from the
site is copied or served.

Standard library only:  python app.py   (listens on $PORT, default 8000)
For a local look without the network:  FEED_FILE=rss.xml python app.py
"""

import html
import html.parser
import os
import threading
import time
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

FEED_URL = "https://mgoblog.com/rss.xml"
FEED_FILE = os.environ.get("FEED_FILE")  # read a saved feed instead of fetching
REFRESH = 600  # seconds between fetches, however many people load the page
SETUP_URL = "https://nccoston.github.io/nccoston/mgoclean/"
USER_AGENT = "MGoClean-headlines/1.0 (feed reader; +https://nccoston.github.io/nccoston/mgoclean/)"
DC = "{http://purl.org/dc/elements/1.1/}"

try:
    from zoneinfo import ZoneInfo
    EASTERN = ZoneInfo("America/Detroit")
except Exception:  # no tz database: fall back to a fixed offset
    EASTERN = timezone(timedelta(hours=-5))


class FirstLine(html.parser.HTMLParser):
    """Text of the first real paragraph of a post, skipping the title field."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.depth_p = 0
        self.skip = 0
        self.buf = []
        self.found = ""

    def handle_starttag(self, tag, attrs):
        cls = dict(attrs).get("class") or ""
        if tag in ("script", "style") or "field--name-title" in cls:
            self.skip += 1
        if tag == "p":
            self.depth_p += 1
            self.buf = []

    def handle_endtag(self, tag):
        if tag in ("script", "style", "span") and self.skip:
            self.skip -= 1
        if tag == "p" and self.depth_p:
            self.depth_p -= 1
            text = " ".join("".join(self.buf).split())
            if not self.found and len(text) > 40:
                self.found = text

    def handle_data(self, data):
        if self.depth_p and not self.skip:
            self.buf.append(data)


def first_line(desc, limit=240):
    p = FirstLine()
    try:
        p.feed(desc or "")
    except Exception:
        return ""
    t = p.found
    if len(t) > limit:
        t = t[:limit].rsplit(" ", 1)[0] + "…"
    return t


def parse(xml_bytes):
    root = ET.fromstring(xml_bytes)
    posts = []
    for it in root.iter("item"):
        when = None
        try:
            when = parsedate_to_datetime(it.findtext("pubDate") or "").astimezone(EASTERN)
        except Exception:
            pass
        link = (it.findtext("link") or "").strip()
        if not link.startswith("https://mgoblog.com/"):
            continue  # only ever link to the site itself
        posts.append({
            "title": (it.findtext("title") or "").strip(),
            "link": link,
            "author": (it.findtext(DC + "creator") or "").strip(),
            "when": when,
            "line": first_line(it.findtext("description")),
        })
    return posts


class Feed:
    def __init__(self):
        self.lock = threading.Lock()
        self.posts = []
        self.fetched = 0.0   # when we last tried
        self.updated = None  # when we last succeeded
        self.error = ""

    def get(self):
        with self.lock:
            if time.time() - self.fetched >= REFRESH or not self.posts:
                self.fetched = time.time()
                try:
                    if FEED_FILE:
                        with open(FEED_FILE, "rb") as f:
                            data = f.read()
                    else:
                        req = urllib.request.Request(FEED_URL, headers={
                            "User-Agent": USER_AGENT,
                            "Accept": "application/rss+xml, application/xml;q=0.9",
                        })
                        with urllib.request.urlopen(req, timeout=15) as r:
                            data = r.read(5_000_000)
                    posts = parse(data)
                    if posts:
                        self.posts = posts
                        self.updated = datetime.now(EASTERN)
                        self.error = ""
                    else:
                        self.error = "The feed came back empty."
                except Exception as e:  # keep showing what we had
                    self.error = "MGoBlog's feed couldn't be reached just now."
                    print("feed fetch failed:", repr(e), flush=True)
            return list(self.posts), self.updated, self.error


FEED = Feed()


def fmt(dt):
    if not dt:
        return ""
    hour = dt.strftime("%I").lstrip("0")
    return f"{dt.strftime('%B')} {dt.day}, {dt.year}, {hour}:{dt.strftime('%M')}{dt.strftime('%p').lower()}"


def ago(dt):
    if not dt:
        return "never"
    s = int((datetime.now(EASTERN) - dt).total_seconds())
    if s < 60:
        return "just now"
    m = s // 60
    return f"{m} minute{'s' if m != 1 else ''} ago" if m < 60 else f"{m // 60} hour{'s' if m // 60 != 1 else ''} ago"


CSS = """
:root { --bg:#fff; --text:#000; --link:#00e; --link-visited:#551a8b; --muted:#333; --hint:#555; --faint:#777;
  --border:#999; --flash-bg:#ffeaea; --flash-border:#c00; color-scheme:light dark; }
@media (prefers-color-scheme: dark) {
  :root { --bg:#1a1a1b; --text:#d7d7d7; --link:#8ab4f8; --link-visited:#c58af9; --muted:#aaa; --hint:#999; --faint:#888;
    --border:#555; --flash-bg:#3a1f1f; --flash-border:#c66; }
}
body { font-family:Verdana, Geneva, sans-serif; font-size:13px; background:var(--bg); color:var(--text); margin:12px 16px; }
a { color:var(--link); }
a:visited { color:var(--link-visited); }
.board-title { text-align:center; font-size:22px; margin:14px 0 10px; }
.board-title a, .board-title a:visited { color:inherit; text-decoration:none; }
.links-row, .nav-row { text-align:center; margin:9px 0; }
.nav-row { font-size:12px; color:var(--hint); }
main { max-width:860px; margin:0 auto; }
ul.thread-list { list-style-type:disc; margin:4px 0 4px 22px; padding:0; }
ul.thread-list li { margin:5px 0; }
.byline { font-size:11px; }
.byline b { font-size:12px; }
.byline i { color:var(--muted); }
.line { font-size:12px; color:var(--hint); margin:2px 0 8px; line-height:1.45; }
.flash { border:1px solid var(--flash-border); background:var(--flash-bg); padding:4px 10px; margin:10px auto; max-width:600px; text-align:center; }
.footer { margin-top:40px; text-align:center; font-size:11px; color:var(--faint); }
.footer a { color:var(--faint); }
@media (max-width:480px) { body { margin:12px 8px; } .links-row, .nav-row { font-size:12px; } }
"""


def page():
    posts, updated, error = FEED.get()
    e = html.escape
    items = []
    for p in posts:
        by = f' - By <b>{e(p["author"])}</b>' if p["author"] else ""
        when = f' <i>{e(fmt(p["when"]))}</i>' if p["when"] else ""
        line = f'<div class="line">{e(p["line"])}</div>' if p["line"] else ""
        items.append(f'<li><a href="{e(p["link"])}">{e(p["title"])}</a><span class="byline">{by}{when}</span>{line}</li>')
    body = "<ul class=\"thread-list\">" + "".join(items) + "</ul>" if items else ""
    flash = f'<div class="flash">{e(error)}</div>' if error else ""
    if not items and not error:
        flash = '<div class="flash">No posts in the feed right now.</div>'
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>MGoClean headlines</title>
<style>{CSS}</style>
</head>
<body>
<h1 class="board-title"><a href="/">MGoClean</a></h1>
<p class="links-row"><a href="https://mgoblog.com/">MGoBlog</a> || <a href="https://mgoblog.com/mgoboard">MGoBoard</a> || <a href="https://mgoblog.com/diaries">Diaries</a> || <a href="{SETUP_URL}">Get the MGoClean bookmark</a></p>
<p class="nav-row">The latest from MGoBlog · checked {e(ago(updated))}</p>
<main>{flash}{body}</main>
<p class="footer">Headlines from MGoBlog's RSS feed. Every link goes to the post on mgoblog.com. Not made by MGoBlog.</p>
</body>
</html>"""


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path in ("/healthz", "/healthz/"):
            return self.send("ok", "text/plain; charset=utf-8")
        if self.path.split("?")[0] not in ("/", "/index.html"):
            return self.send("Not found", "text/plain; charset=utf-8", 404)
        self.send(page(), "text/html; charset=utf-8", cache="public, max-age=120")

    do_HEAD = do_GET

    def send(self, text, ctype, status=200, cache="no-store"):
        data = text.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", cache)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    def log_message(self, fmt_, *args):
        pass  # keep the logs to feed problems


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8000"))
    print(f"MGoClean headlines on :{port}", flush=True)
    ThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()
