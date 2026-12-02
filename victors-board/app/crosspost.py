"""Send a post to a Discourse board, as a new topic under the board's
account there. Off until the environment names the place:

    DISCOURSE_URL        https://bluebyninety.com
    DISCOURSE_API_KEY    an admin-made key scoped to the user below
    DISCOURSE_API_USER   the username the topics appear under
    DISCOURSE_CATEGORY   the category id the topics land in
    DISCOURSE_TAGS       tags on every topic, comma-separated (intel)
    DISCOURSE_NAME       what the link on a post calls the place (BB90)

The board's posts are a safe HTML subset plus bare URLs; Discourse wants
Markdown. to_markdown turns one into the other, and bare links stay bare
so Discourse makes its own preview of them."""

import os
import re
from html import unescape
from html.parser import HTMLParser

URL = (os.environ.get("DISCOURSE_URL") or "").rstrip("/")
API_KEY = os.environ.get("DISCOURSE_API_KEY") or ""
API_USER = os.environ.get("DISCOURSE_API_USER") or ""
CATEGORY = os.environ.get("DISCOURSE_CATEGORY") or ""
TAGS = [t.strip() for t in (os.environ.get("DISCOURSE_TAGS") or "").split(",") if t.strip()]
NAME = os.environ.get("DISCOURSE_NAME") or "BB90"


def enabled():
    return bool(URL and API_KEY and API_USER)


class _ToMarkdown(HTMLParser):
    WRAP = {"b": "**", "strong": "**", "i": "*", "em": "*", "s": "~~", "strike": "~~",
            "tt": "`", "u": ""}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out = []
        self.link = None       # href of the <a> we're inside
        self.link_text = []
        self.list = []         # "ul" / "ol" stack
        self.quote = 0

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag in self.WRAP:
            self.out.append(self.WRAP[tag])
        elif tag == "br":
            self.out.append("\n" + ("> " if self.quote else ""))
        elif tag == "p":
            self.out.append("\n\n")
        elif tag == "a" and a.get("href"):
            self.link, self.link_text = a["href"], []
        elif tag == "img" and a.get("src"):
            self.out.append("\n![](%s)\n" % a["src"])
        elif tag in ("ul", "ol"):
            self.list.append(tag)
            self.out.append("\n")
        elif tag == "li":
            self.out.append("\n" + ("1. " if self.list and self.list[-1] == "ol" else "- "))
        elif tag == "blockquote":
            self.quote += 1
            self.out.append("\n> ")
        elif tag == "hr":
            self.out.append("\n\n---\n\n")
        elif tag == "pre":
            self.out.append("\n```\n")

    def handle_endtag(self, tag):
        if tag in self.WRAP:
            self.out.append(self.WRAP[tag])
        elif tag == "a" and self.link is not None:
            text = "".join(self.link_text).strip() or self.link
            self.out.append(self.link if text == self.link else "[%s](%s)" % (text, self.link))
            self.link = None
        elif tag in ("ul", "ol"):
            if self.list:
                self.list.pop()
            self.out.append("\n")
        elif tag == "blockquote":
            self.quote = max(0, self.quote - 1)
            self.out.append("\n\n")
        elif tag == "pre":
            self.out.append("\n```\n")
        elif tag == "p":
            self.out.append("\n")

    def handle_data(self, data):
        if self.link is not None:
            self.link_text.append(data)
        else:
            self.out.append(data.replace("\n", "\n> ") if self.quote else data)

    def result(self):
        text = "".join(self.out)
        text = re.sub(r"[ \t]+\n", "\n", text)
        text = re.sub(r"\n{3,}", "\n\n", text)
        return text.strip()


def to_markdown(body):
    """A post body (the board's HTML subset, newlines meaningful) -> Markdown."""
    if not body:
        return ""
    p = _ToMarkdown()
    p.feed(body)
    p.close()
    return p.result()


def topic_body(msg, source_url):
    """The Markdown Discourse gets: the body, the attached picture, and one
    quiet line back to the original."""
    parts = [to_markdown(msg["body"] or "")]
    if msg["image_url"]:
        img = msg["image_url"]
        if img.startswith("/"):
            img = source_url.split("/message/")[0] + img
        parts.append("![](%s)" % img)
    parts.append("*Posted first on [The Victors](%s).*" % source_url)
    return "\n\n".join(p for p in parts if p)


def clean_title(subject):
    """A subject line as a topic title: the board's subject-only markers go."""
    t = re.sub(r"\s*(\(nm\)|\bnm|\bn/m|\*+)\s*$", "", subject or "", flags=re.IGNORECASE).strip()
    return t or (subject or "").strip()


POST = None   # tests put a stand-in for requests.post here


def send(msg, source_url, post=None):
    """Create the topic; return its URL. Raises on any failure, with
    Discourse's words when it has them."""
    if post is None and POST is None:
        import requests
        post = requests.post
    post = post or POST
    payload = {"title": clean_title(msg["subject"]), "raw": topic_body(msg, source_url)}
    if CATEGORY.isdigit():
        payload["category"] = int(CATEGORY)
    if TAGS:
        payload["tags"] = TAGS
    r = post(URL + "/posts.json", json=payload, timeout=20,
             headers={"Api-Key": API_KEY, "Api-Username": API_USER, "Accept": "application/json"})
    if r.status_code >= 400:
        try:
            why = "; ".join(r.json().get("errors") or []) or r.text[:200]
        except ValueError:
            why = r.text[:200]
        raise RuntimeError("%s said %s: %s" % (NAME, r.status_code, why))
    d = r.json()
    return "%s/t/%s/%s" % (URL, d.get("topic_slug") or "topic", d.get("topic_id"))
