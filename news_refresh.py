# -*- coding: utf-8 -*-
"""Fetch RSS/Atom feeds grouped by field and write news_data.js for news.html.
Run:  python -X utf8 -I roadmap_site\\news_refresh.py
Standard library only. Keeps items from the last DAYS days, up to PER_FEED per feed.
"""
import json, re, sys, time, html, os
import urllib.request, urllib.error
import xml.etree.ElementTree as ET
from datetime import datetime, timezone, timedelta
from email.utils import parsedate_to_datetime
from concurrent.futures import ThreadPoolExecutor

DAYS = 60
PER_FEED = 12
TIMEOUT = 45
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "news_data.js")

FIELDS = [
  ("ai", "AI engineering and LLMs", [
    ("Simon Willison", "https://simonwillison.net/atom/everything/"),
    ("Latent Space", "https://www.latent.space/feed"),
    ("OpenAI news", "https://openai.com/news/rss.xml"),
    ("Google AI blog", "https://blog.google/technology/ai/rss/"),
    ("Hugging Face blog", "https://huggingface.co/blog/feed.xml"),
    ("Interconnects (Nathan Lambert)", "https://www.interconnects.ai/feed"),
    ("Ahead of AI (Raschka)", "https://magazine.sebastianraschka.com/feed"),
    ("Import AI", "https://importai.substack.com/feed"),
    ("Hacker News: LLM (50+ points)", "https://hnrss.org/newest?q=LLM&points=50"),
    ("MIT Technology Review: AI", "https://www.technologyreview.com/topic/artificial-intelligence/feed"),
    ("The Verge: AI", "https://www.theverge.com/rss/ai-artificial-intelligence/index.xml"),
  ]),
  ("research", "ML research (arXiv, new each day)", [
    ("arXiv cs.CL (language)", "https://rss.arxiv.org/rss/cs.CL"),
    ("arXiv cs.LG (learning)", "https://rss.arxiv.org/rss/cs.LG"),
    ("arXiv cs.CV (vision)", "https://rss.arxiv.org/rss/cs.CV"),
    ("arXiv cs.AI", "https://rss.arxiv.org/rss/cs.AI"),
  ]),
  ("swe", "Software engineering", [
    ("Hacker News best", "https://hnrss.org/best"),
    ("The Pragmatic Engineer", "https://newsletter.pragmaticengineer.com/feed"),
    ("ByteByteGo", "https://blog.bytebytego.com/feed"),
    ("GitHub blog", "https://github.blog/feed/"),
    ("React blog", "https://react.dev/rss.xml"),
    ("InfoQ", "https://feed.infoq.com/"),
    ("Python Insider", "https://blog.python.org/feeds/posts/default?alt=rss"),
  ]),
  ("de", "Data engineering", [
    ("Data Engineering Weekly", "https://www.dataengineeringweekly.com/feed"),
    ("Databricks blog", "https://www.databricks.com/feed"),
    ("dbt developer blog", "https://docs.getdbt.com/blog/rss.xml"),
  ]),
  ("health", "Healthcare AI and digital health", [
    ("npj Digital Medicine", "https://www.nature.com/npjdigitalmed.rss"),
    ("Fierce Healthcare", "https://www.fiercehealthcare.com/rss/xml"),
    ("STAT News", "https://www.statnews.com/feed/"),
    ("MedCity News", "https://medcitynews.com/feed/"),
    ("Nature Medicine", "https://www.nature.com/nm.rss"),
  ]),
  ("jobs", "Jobs, hiring and immigration", [
    ("Hacker News: who is hiring", "https://hnrss.org/whoishiring/jobs"),
    ("Hacker News: hiring (30+ points)", "https://hnrss.org/newest?q=hiring&points=30"),
    ("Hacker News: H-1B (20+ points)", "https://hnrss.org/newest?q=H-1B&points=20"),
  ]),
]

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) news-refresh/1.0"

def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/rss+xml, application/atom+xml, application/xml, text/xml, */*"})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
        return r.read()

def text(el):
    return (el.text or "").strip() if el is not None else ""

def strip_html(s):
    s = re.sub(r"<[^>]+>", " ", s or "")
    s = html.unescape(s)
    return re.sub(r"\s+", " ", s).strip()

def parse_date(s):
    if not s: return None
    s = s.strip()
    try:
        return parsedate_to_datetime(s).astimezone(timezone.utc)
    except Exception:
        pass
    for fmt in ("%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M:%S.%f%z", "%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%d"):
        try:
            d = datetime.strptime(s.replace("Z", "+0000") if fmt.endswith("%z") else s, fmt)
            return (d if d.tzinfo else d.replace(tzinfo=timezone.utc)).astimezone(timezone.utc)
        except Exception:
            continue
    return None

def parse_loose(raw):
    txt = raw.decode("utf-8", "replace")
    items = []
    for block in re.findall(r"<item\b.*?</item>", txt, flags=re.S | re.I):
        def g(tag):
            m = re.search(r"<%s\b[^>]*>(.*?)</%s>" % (tag, tag), block, flags=re.S | re.I)
            v = m.group(1) if m else ""
            v = re.sub(r"^\s*<!\[CDATA\[(.*?)\]\]>\s*$", r"\1", v, flags=re.S)
            return v.strip()
        items.append({"title": strip_html(g("title")), "url": strip_html(g("link")), "date": parse_date(strip_html(g("pubDate") or g("dc:date"))), "summary": strip_html(g("description"))[:220]})
    return items

def parse(xml_bytes):
    try:
        root = ET.fromstring(xml_bytes)
    except ET.ParseError:
        return parse_loose(xml_bytes)
    ns = {"a": "http://www.w3.org/2005/Atom", "dc": "http://purl.org/dc/elements/1.1/", "content": "http://purl.org/rss/1.0/modules/content/"}
    items = []
    tag = root.tag.lower()
    if tag.endswith("feed"):  # Atom
        for e in root.findall("a:entry", ns):
            link = ""
            for l in e.findall("a:link", ns):
                if l.get("rel", "alternate") == "alternate" and l.get("href"):
                    link = l.get("href"); break
            if not link and e.find("a:link", ns) is not None:
                link = e.find("a:link", ns).get("href", "")
            items.append({
                "title": strip_html(text(e.find("a:title", ns))),
                "url": link,
                "date": parse_date(text(e.find("a:published", ns)) or text(e.find("a:updated", ns))),
                "summary": strip_html(text(e.find("a:summary", ns)) or text(e.find("a:content", ns)))[:220],
            })
    else:  # RSS 2.0 / RDF
        channel = root.find("channel")
        nodes = channel.findall("item") if channel is not None else root.findall("{http://purl.org/rss/1.0/}item")
        for it in nodes:
            def f(name):
                el = it.find(name)
                if el is None: el = it.find("{http://purl.org/rss/1.0/}" + name)
                return text(el)
            date = f("pubDate") or text(it.find("dc:date", ns))
            items.append({
                "title": strip_html(f("title")),
                "url": f("link") or (it.find("guid").text if it.find("guid") is not None else ""),
                "date": parse_date(date),
                "summary": strip_html(f("description") or text(it.find("content:encoded", ns)))[:220],
            })
    return items

def load_feed(field, name, url):
    try:
        raw = fetch(url)
        items = parse(raw)
    except urllib.error.HTTPError as e:
        return {"field": field, "name": name, "url": url, "ok": False, "error": f"HTTP {e.code}", "items": []}
    except Exception as e:
        return {"field": field, "name": name, "url": url, "ok": False, "error": type(e).__name__ + ": " + str(e)[:80], "items": []}
    cutoff = datetime.now(timezone.utc) - timedelta(days=DAYS)
    keep = []
    for it in items:
        if not it["title"] or not it["url"]: continue
        if it["date"] and it["date"] < cutoff: continue
        keep.append(it)
    keep.sort(key=lambda x: x["date"] or datetime.min.replace(tzinfo=timezone.utc), reverse=True)
    keep = keep[:PER_FEED]
    for it in keep:
        it["date"] = it["date"].strftime("%Y-%m-%d") if it["date"] else ""
    return {"field": field, "name": name, "url": url, "ok": True, "items": keep}

def main():
    jobs = [(fid, name, url) for fid, _, feeds in FIELDS for name, url in feeds]
    with ThreadPoolExecutor(max_workers=8) as ex:
        results = list(ex.map(lambda j: load_feed(*j), jobs))
    data = {
        "generated": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "days": DAYS,
        "fields": [{"id": fid, "title": title} for fid, title, _ in FIELDS],
        "feeds": results,
    }
    with open(OUT, "w", encoding="utf-8") as f:
        f.write("// generated by news_refresh.py; do not edit by hand\nconst NEWS = ")
        f.write(json.dumps(data, ensure_ascii=False, indent=1))
        f.write(";\n")
    ok = sum(1 for r in results if r["ok"]); n = sum(len(r["items"]) for r in results)
    print(f"{ok}/{len(results)} feeds ok, {n} items, written {OUT}")
    for r in results:
        if not r["ok"]: print("  FAILED", r["name"], "->", r["error"])
        elif not r["items"]: print("  EMPTY ", r["name"])

if __name__ == "__main__":
    main()
