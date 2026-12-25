"""Build the static GitHub Pages site (feed.xml + index.html) from data/summaries/.

Usage:
    python src/build_feed.py [output_dir]    # default: _site

SITE_URL (env) is the public base URL of the site. Only needs the `markdown` package.
"""
import html
import os
import re
import sys
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from email.utils import format_datetime
from pathlib import Path

import markdown
from markdown.extensions import Extension
from markdown.treeprocessors import Treeprocessor

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from src.summary_store import load_summaries  # noqa: E402

DEFAULT_SITE_URL = "https://zacsadan.github.io/podcasts-summary"
FEED_TITLE = "סיכומי פודקאסטים ו-YouTube"
FEED_DESCRIPTION = "סיכומים מלאים בעברית של פרקי פודקאסטים וסרטוני YouTube חדשים"

NS_CONTENT = "http://purl.org/rss/1.0/modules/content/"
NS_ATOM = "http://www.w3.org/2005/Atom"
NS_DC = "http://purl.org/dc/elements/1.1/"
ET.register_namespace("content", NS_CONTENT)
ET.register_namespace("atom", NS_ATOM)
ET.register_namespace("dc", NS_DC)

_XML_INVALID_RE = re.compile("[^\t\n\r\u0020-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]")
_BARE_URL_RE = re.compile(r'(?<![(<\[\w"/])https?://[^\s<>()\[\]]*[^\s<>()\[\].,;:!?*"\']')
_LIST_ITEM_RE = re.compile(r"^\s*(?:[*+-]|\d+\.)\s+\S")


# ── Markdown → safe HTML ──────────────────────────────────────────────────────

def _is_web_url(url: str) -> bool:
    return url.lower().startswith(("http://", "https://"))


class _SafeLinks(Treeprocessor):
    def run(self, root):
        for el in root.iter():
            for attr in ("href", "src"):
                if attr in el.attrib and not _is_web_url(el.attrib[attr]):
                    del el.attrib[attr]


class _SafeExtension(Extension):
    """Model output is untrusted: show raw HTML as text and allow only http(s) links."""

    def extendMarkdown(self, md):
        md.preprocessors.deregister("html_block")
        md.inlinePatterns.deregister("html")
        # Models indent nested bullets loosely; never read that as a code block.
        md.parser.blockprocessors.deregister("code")
        md.treeprocessors.register(_SafeLinks(md), "safe_links", 0)


def md_to_html(text: str) -> str:
    text = _BARE_URL_RE.sub(r"<\g<0>>", text)
    lines = []
    for line in text.split("\n"):
        # Markdown needs a blank line before a list; models often omit it.
        if _LIST_ITEM_RE.match(line) and lines and lines[-1].strip() \
                and not _LIST_ITEM_RE.match(lines[-1]):
            lines.append("")
        lines.append(line)
    rendered = markdown.markdown("\n".join(lines), tab_length=2,
                                 extensions=["nl2br", "sane_lists", _SafeExtension()])
    return rendered.replace("**", "")  # unmatched bold markers left by the model


def _description_to_html(raw: str) -> str:
    """Feed descriptions are HTML or plain text; reduce both to text paragraphs."""
    text = re.sub(r"(?i)<br\s*/?>|</(?:p|div|li|h\d)>", "\n", raw)
    text = html.unescape(re.sub(r"<[^>]+>", " ", text))
    paragraphs = (re.sub(r"\s+", " ", line).strip() for line in text.split("\n"))
    return "".join(f'<p dir="auto">{html.escape(p)}</p>' for p in paragraphs if p)


# ── Feed ──────────────────────────────────────────────────────────────────────

def item_html(rec: dict) -> str:
    published = datetime.fromisoformat(rec["published"])
    source = "YouTube" if rec.get("feed_type") == "youtube_rss" else "Podcast"
    parts = [
        f'<p><strong>{html.escape(rec["feed_name"])}</strong> · {source} · '
        f'<span dir="ltr">{published:%d/%m/%Y %H:%M} UTC</span></p>'
    ]
    if rec.get("url") and _is_web_url(rec["url"]):
        parts.append(f'<p><a href="{html.escape(rec["url"])}">קישור לפרק</a></p>')
    if rec.get("hebrew"):
        parts.append(f'<h2>סיכום</h2>{md_to_html(rec["hebrew"])}')
    if rec.get("english"):
        parts.append(f'<div dir="ltr"><h2>English summary</h2>{md_to_html(rec["english"])}</div>')
    if rec.get("description"):
        parts.append(f'<h2>תיאור מקורי</h2>{_description_to_html(rec["description"])}')
    links = [(url, title) for url, title in rec.get("links", []) if _is_web_url(url)]
    if links:
        parts.append("<h2>קישורים</h2><ul>" + "".join(
            f'<li dir="auto"><a href="{html.escape(url)}">{html.escape(title or url)}</a></li>'
            for url, title in links) + "</ul>")
    return f'<div dir="rtl">{"".join(parts)}</div>'


def _excerpt(rec: dict, limit: int = 300) -> str:
    body = md_to_html(rec.get("hebrew") or rec.get("english") or "")
    text = " ".join(html.unescape(re.sub(r"<[^>]+>", " ", body)).split())
    return text if len(text) <= limit else text[:limit].rsplit(" ", 1)[0] + "…"


def build_rss(records: list[dict], site_url: str) -> bytes:
    def add(parent, tag, text, **attrs):
        el = ET.SubElement(parent, tag, attrs)
        el.text = _XML_INVALID_RE.sub("", text)
        return el

    rss = ET.Element("rss", {"version": "2.0"})
    channel = ET.SubElement(rss, "channel")
    add(channel, "title", FEED_TITLE)
    add(channel, "link", f"{site_url}/")
    add(channel, "description", FEED_DESCRIPTION)
    add(channel, "language", "he")
    add(channel, "lastBuildDate", format_datetime(datetime.now(timezone.utc)))
    ET.SubElement(channel, f"{{{NS_ATOM}}}link", {
        "href": f"{site_url}/feed.xml", "rel": "self", "type": "application/rss+xml"})

    for rec in records:
        item = ET.SubElement(channel, "item")
        add(item, "title", f'{rec["feed_name"]} — {rec["title"]}')
        if rec.get("url") and _is_web_url(rec["url"]):
            add(item, "link", rec["url"])
        add(item, "guid", rec["id"], isPermaLink="false")
        # Generation time, not episode time: episodes can be days old when
        # summarized, and readers would bury them below already-read items.
        add(item, "pubDate", format_datetime(datetime.fromisoformat(rec["generated"])))
        add(item, f"{{{NS_DC}}}creator", rec.get("author") or rec["feed_name"])
        add(item, "description", _excerpt(rec))
        add(item, f"{{{NS_CONTENT}}}encoded", item_html(rec))
    return ET.tostring(rss, encoding="utf-8", xml_declaration=True)


def build_index(records: list[dict]) -> str:
    rows = "".join(
        f'<details><summary><strong>{html.escape(r["feed_name"])}</strong> — '
        f'{html.escape(r["title"])}</summary>{item_html(r)}</details>\n'
        for r in records
    ) or "<p>עדיין אין סיכומים.</p>"
    return f"""<!DOCTYPE html>
<html lang="he" dir="rtl">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{FEED_TITLE}</title>
<link rel="alternate" type="application/rss+xml" title="{FEED_TITLE}" href="feed.xml">
<style>
:root {{ color-scheme: light dark; }}
body {{ font: 1rem/1.6 system-ui, sans-serif; max-width: 48rem; margin: 2rem auto; padding: 0 1rem; overflow-wrap: anywhere; }}
details {{ border-bottom: 1px solid #8886; padding: .6rem 0; }}
summary {{ cursor: pointer; }}
</style>
</head>
<body>
<h1>{FEED_TITLE}</h1>
<p>{FEED_DESCRIPTION}. <a href="feed.xml">הרשמה ב-RSS</a></p>
{rows}</body>
</html>
"""


def main():
    out = Path(sys.argv[1] if len(sys.argv) > 1 else "_site")
    site_url = (os.environ.get("SITE_URL") or DEFAULT_SITE_URL).rstrip("/")
    records = load_summaries()
    out.mkdir(parents=True, exist_ok=True)
    (out / "feed.xml").write_bytes(build_rss(records, site_url))
    (out / "index.html").write_text(build_index(records), encoding="utf-8")
    print(f"Built feed with {len(records)} item(s) in {out}")


if __name__ == "__main__":
    main()
