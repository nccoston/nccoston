"""The Links page: the board's must-know list, each site called for its
logo, what it says about itself, and what it posted last.

The list lives in links.json. The live part (the site's description, its
logo, the newest item from its feed) is fetched by the board, kept in
memory, and refreshed in the background every half hour, so a page load
never waits on another site and a site that is down just shows its name.

The logo is the site's own: the largest touch icon or favicon its page
announces, saved on the board's disk and served from there, so every
load is quick and nothing hotlinks. links.json can name a logo outright
("logo": an address) where a site's icon is not the mark it goes by.

    FETCH:       tests put a stand-in for the HTTP getter here (text)
    FETCH_BYTES: and for the logo download (bytes)
"""
import json
import os
import re
import threading
import time
import xml.etree.ElementTree as ET
from html import unescape
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin

LINKS_FILE = Path(__file__).resolve().parent / "links.json"
LOGO_DIR = Path(os.environ.get("DATA_DIR", str(Path(__file__).resolve().parent / "data"))) / "links"
# The big sites turn away anything that doesn't look like a browser, so
# the board asks the way a browser does.
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko)"
      " Chrome/131.0.0.0 Safari/537.36")
# Where a site won't hand its page (or its icon) to a server at all, its
# icon still comes from Google's favicon service, which holds the mark
# every browser tab shows for it.
FAVICONS = "https://www.google.com/s2/favicons?sz=128&domain=%s"
TTL = 30 * 60          # seconds a fetched picture of a site is good for
TIMEOUT = 8
FETCH = None           # test hook: fetch(url) -> (status, text, final_url)
FETCH_BYTES = None     # test hook: fetch_bytes(url) -> (status, bytes, content_type)
LOGO_TYPES = {"image/png": ".png", "image/jpeg": ".jpg", "image/x-icon": ".ico", "image/vnd.microsoft.icon": ".ico",
              "image/svg+xml": ".svg", "image/webp": ".webp", "image/gif": ".gif"}

_cache = {}            # url -> {"at": monotonic, "meta": {...}}
_lock = threading.Lock()
_thread = [None]


def load():
    return json.loads(LINKS_FILE.read_text())["sites"]


def slug(site):
    return re.sub(r"[^a-z0-9]+", "-", site["name"].lower()).strip("-") or "site"


def _get(url):
    if FETCH is not None:
        return FETCH(url)
    import requests
    r = requests.get(url, headers={"User-Agent": UA, "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                                   "Accept-Language": "en-US,en;q=0.9"},
                     timeout=TIMEOUT, allow_redirects=True)
    return r.status_code, r.text, r.url


def _get_bytes(url):
    if FETCH_BYTES is not None:
        return FETCH_BYTES(url)
    import requests
    r = requests.get(url, headers={"User-Agent": UA, "Accept": "image/*,*/*"}, timeout=TIMEOUT,
                     allow_redirects=True, stream=True)
    data = r.raw.read(2_000_000 + 1, decode_content=True)
    return r.status_code, data, (r.headers.get("Content-Type") or "").split(";")[0].strip().lower()


class _Head(HTMLParser):
    """Title, description, icons and feed address from a page's head."""

    def __init__(self):
        super().__init__()
        self.title = ""
        self._in_title = False
        self.meta = {}
        self.icons = []        # (score, href): the biggest, best-named icon wins
        self.feed_url = None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "title":
            self._in_title = True
        elif tag == "meta":
            key = (a.get("property") or a.get("name") or "").lower()
            if key and a.get("content") and key not in self.meta:
                self.meta[key] = a["content"].strip()
        elif tag == "link":
            rel = (a.get("rel") or "").lower().split()
            href = a.get("href")
            if href and any("icon" in r for r in rel):
                m = re.search(r"(\d+)x\d+", a.get("sizes") or "")
                size = int(m.group(1)) if m else (180 if "apple-touch-icon" in rel else 16)
                score = size + (1000 if "apple-touch-icon" in rel else 0) + (500 if "mask-icon" in rel else 0)
                self.icons.append((score, href))
            if href and "alternate" in rel and (a.get("type") or "") in ("application/rss+xml", "application/atom+xml") \
                    and self.feed_url is None:
                self.feed_url = href

    def handle_endtag(self, tag):
        if tag == "title":
            self._in_title = False

    def handle_data(self, data):
        if self._in_title:
            self.title += data


def _latest(feed_xml):
    """The newest entry of an RSS or Atom feed: title, link, when."""
    try:
        root = ET.fromstring(feed_xml)
    except ET.ParseError:
        return None
    ns = {"a": "http://www.w3.org/2005/Atom"}
    item = root.find(".//item")
    if item is not None:
        return {"title": unescape((item.findtext("title") or "").strip()),
                "url": (item.findtext("link") or "").strip(), "when": (item.findtext("pubDate") or "").strip()}
    entry = root.find(".//a:entry", ns)
    if entry is not None:
        link_el = entry.find("a:link", ns)
        return {"title": unescape((entry.findtext("a:title", default="", namespaces=ns) or "").strip()),
                "url": (link_el.get("href") if link_el is not None else "") or "",
                "when": (entry.findtext("a:updated", default="", namespaces=ns)
                         or entry.findtext("a:published", default="", namespaces=ns) or "").strip()}
    return None


def _nice_when(raw):
    """A feed's date as 'Dec 6', or '' when it can't be read."""
    from email.utils import parsedate_to_datetime
    from datetime import datetime
    if not raw:
        return ""
    try:
        dt = parsedate_to_datetime(raw)
    except (TypeError, ValueError):
        try:
            dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except ValueError:
            return ""
    return dt.strftime("%b %-d")


def _save_logo(site, url):
    """Download a site's logo onto the board's disk; the file name, or None."""
    try:
        status, data, ctype = _get_bytes(url)
    except Exception:
        return None
    ext = LOGO_TYPES.get(ctype) or {".png": ".png", ".jpg": ".jpg", ".jpeg": ".jpg", ".ico": ".ico", ".svg": ".svg",
                                     ".webp": ".webp", ".gif": ".gif"}.get(Path(url.split("?")[0]).suffix.lower())
    if status != 200 or not data or len(data) > 2_000_000 or not ext:
        return None
    LOGO_DIR.mkdir(parents=True, exist_ok=True)
    name = slug(site) + ext
    (LOGO_DIR / name).write_bytes(data)
    return name


def logo_file(site):
    """The logo already on disk for a site, if any (it survives a restart)."""
    if not LOGO_DIR.exists():
        return None
    for p in LOGO_DIR.glob(slug(site) + ".*"):
        return p.name
    return None


def fetch_site(site):
    """What one site says about itself right now. Never raises."""
    meta = {"title": "", "description": "", "logo": logo_file(site), "latest": None, "ok": False}
    host = re.sub(r"^www\.", "", site["url"].split("//", 1)[-1].split("/", 1)[0])

    def fallback_logo():
        if not meta["logo"]:
            meta["logo"] = _save_logo(site, site.get("logo") or FAVICONS % host)

    try:
        try:
            status, html, final = _get(site["url"])
        except Exception as e:
            print("links: %s: %r" % (site["name"], e), flush=True)
            fallback_logo()
            return meta
        if status != 200 or not html:
            print("links: %s answered %s" % (site["name"], status), flush=True)
            fallback_logo()
            if site.get("feed"):
                try:
                    fs, fx, _ = _get(site["feed"])
                    latest = _latest(fx) if fs == 200 and fx else None
                    if latest and latest["title"]:
                        latest["when"] = _nice_when(latest["when"])
                        meta["latest"] = latest
                        meta["ok"] = True
                    else:
                        print("links: %s feed answered %s" % (site["name"], fs), flush=True)
                except Exception as e:
                    print("links: %s feed: %r" % (site["name"], e), flush=True)
            return meta
        head = _Head()
        head.feed(html[:200000])
        meta["ok"] = True
        meta["title"] = re.sub(r"\s+", " ", unescape(head.meta.get("og:site_name") or head.title or "")).strip()[:80]
        meta["description"] = re.sub(r"\s+", " ", unescape(
            head.meta.get("og:description") or head.meta.get("description") or "")).strip()[:220]
        logo_url = site.get("logo") or (urljoin(final, max(head.icons)[1]) if head.icons else urljoin(final, "/favicon.ico"))
        saved = _save_logo(site, logo_url)
        if saved:
            meta["logo"] = saved
        fallback_logo()
        feed_url = site.get("feed") or (urljoin(final, head.feed_url) if head.feed_url else None)
        if feed_url:
            try:
                fs, fx, _ = _get(feed_url)
                if fs == 200 and fx:
                    latest = _latest(fx)
                    if latest and latest["title"]:
                        latest["when"] = _nice_when(latest["when"])
                        meta["latest"] = latest
                else:
                    print("links: %s feed answered %s" % (site["name"], fs), flush=True)
            except Exception as e:
                print("links: %s feed: %r" % (site["name"], e), flush=True)
    except Exception as e:
        print("links: %s: %r" % (site["name"], e), flush=True)
    return meta


def picture(site):
    """The cached picture of a site, or the bare one while none is in."""
    c = _cache.get(site["url"])
    return c["meta"] if c else {"title": "", "description": "", "logo": logo_file(site), "latest": None, "ok": False}


def refresh(sites=None, force=False):
    """Fetch every site whose picture is stale. Safe to call from a thread."""
    now = time.monotonic()
    for site in sites or load():
        c = _cache.get(site["url"])
        if c and not force and now - c["at"] < TTL:
            continue
        meta = fetch_site(site)
        with _lock:
            if meta["ok"] or site["url"] not in _cache:
                _cache[site["url"]] = {"at": now, "meta": meta}
            else:
                _cache[site["url"]]["at"] = now - TTL + 300   # try again in five minutes


def stale():
    now = time.monotonic()
    return any(site["url"] not in _cache or now - _cache[site["url"]]["at"] >= TTL for site in load())


def ensure_fresh():
    """Kick a background refresh if anything is stale. Returns at once."""
    if not stale():
        return
    t = _thread[0]
    if t is not None and t.is_alive():
        return
    t = threading.Thread(target=refresh, daemon=True)
    _thread[0] = t
    t.start()
