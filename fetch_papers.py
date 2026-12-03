#!/usr/bin/env python3
"""Collect new papers for a daily AI digest, as configured in interest.md.

Settings come from the ```config block of interest.md (--config):
  arxiv:      arXiv categories read daily from rss.arxiv.org
  daily:      journals fetched every run (last `daily_days` business days)
  weekly:     journals fetched on `weekly_day` (the 7 days before)
Journals: APS feed codes (prl, prx, prc, prd, pra, prb, pre, prresearch, ...)
via feeds.aps.org, or Crossref aliases (plb, npa, npb, epja, epjc, jpg, ptep,
cpc) / `issn:XXXX-XXXX` via api.crossref.org.

For APS journals, open-access (Creative Commons) articles get their official
abstract from the APS Harvest API (set=openaccess, no authentication).
For other journal items whose feed text is truncated (and always for PRX-type
editorial blurbs and Crossref items), the abstract is filled in via
DOI -> OpenAlex (arXiv ID / abstract index) -> arXiv API (full abstract), with a title / first-author check.

Output (default ./out/YYYYMMDD/):
  <source>.json      machine-readable records
  digest_input.md    compact listing for the AI summariser
  fetch_log.json     config used, per-request status, sizes, coverage warnings

Usage
  python3 fetch_papers.py --config interest.md
  python3 fetch_papers.py --config interest.md --date 2026-11-23 --weekly
  python3 fetch_papers.py --config interest.md --only arxiv,prc --no-enrich
"""
from __future__ import annotations

import argparse
import datetime as dt
import html
import json
import re
import sys
import time
import unicodedata
import xml.etree.ElementTree as ET
from difflib import SequenceMatcher
from pathlib import Path
from urllib.parse import quote, urlparse
from zoneinfo import ZoneInfo

import requests

JST = ZoneInfo("Asia/Tokyo")
UA = "paper-digest/1.0 (personal research feed reader)"

NS = {
    "rdf": "http://www.w3.org/1999/02/22-rdf-syntax-ns#",
    "rss1": "http://purl.org/rss/1.0/",
    "dc": "http://purl.org/dc/elements/1.1/",
    "prism": "http://prismstandard.org/namespaces/basic/2.0/",
    "content": "http://purl.org/rss/1.0/modules/content/",
    "arxiv": "http://arxiv.org/schemas/atom",
    "atom": "http://www.w3.org/2005/Atom",
}

# Minimum seconds between requests to the same host (arXiv API terms: >= 3 s).
MIN_INTERVAL = {
    "export.arxiv.org": 3.5,
    "rss.arxiv.org": 2.0,
    "api.crossref.org": 0.5,
    "api.openalex.org": 0.15,
    "feeds.aps.org": 1.0,
    "harvest.aps.org": 1.0,
}
RETRY_WAITS = (20, 90)  # seconds before 1st / 2nd retry on 429 / 5xx / network error
# The APS CloudFront cache keeps a separate, much staler copy for gzip clients
# (observed: gzip copy a day older than the uncompressed one). Feeds are small,
# so always ask feed hosts for an uncompressed response.
IDENTITY_HOSTS = {"feeds.aps.org", "rss.arxiv.org"}


# --------------------------------------------------------------------------- HTTP
class Fetcher:
    def __init__(self) -> None:
        self.s = requests.Session()
        self.s.headers.update({"User-Agent": UA, "Cache-Control": "no-cache"})
        self.last: dict[str, float] = {}
        self.log: list[dict] = []

    def get(self, url: str, *, label: str, params: dict | None = None,
            timeout: int = 60) -> requests.Response | None:
        host = urlparse(url).hostname or ""
        for attempt in range(len(RETRY_WAITS) + 1):
            wait = MIN_INTERVAL.get(host, 0.5) - (time.time() - self.last.get(host, 0))
            if wait > 0:
                time.sleep(wait)
            entry = {"label": label, "url": url, "params": params, "attempt": attempt + 1}
            try:
                hdrs = {"Accept-Encoding": "identity"} if host in IDENTITY_HOSTS else None
                r = self.s.get(url, params=params, timeout=timeout, headers=hdrs)
                self.last[host] = time.time()
                entry.update(status=r.status_code, bytes=len(r.content),
                             last_modified=r.headers.get("Last-Modified"),
                             cdn_age_s=r.headers.get("Age"))
            except requests.RequestException as e:
                self.last[host] = time.time()
                entry.update(status=None, error=f"{type(e).__name__}: {e}")
                r = None
            self.log.append(entry)
            if r is not None and r.status_code == 200:
                return r
            retryable = r is None or r.status_code == 429 or r.status_code >= 500
            if r is not None and r.status_code == 403 and "blocked" in r.text[:300].lower():
                entry["error"] = "blocked by network policy (proxy)"
                retryable = False
            if not retryable or attempt == len(RETRY_WAITS):
                return None
            time.sleep(RETRY_WAITS[attempt])
        return None


# ------------------------------------------------------------------------ helpers
def clean(s: str | None) -> str:
    if not s:
        return ""
    s = html.unescape(s)
    s = re.sub(r"<[^>]+>", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def norm_title(t: str) -> str:
    t = unicodedata.normalize("NFKD", clean(t)).encode("ascii", "ignore").decode()
    t = re.sub(r"\\mathrm|\\text|\\mathit|\\rm|[${}^_\\]", " ", t)
    return " ".join(re.findall(r"[a-z0-9]+", t.lower()))


def title_similarity(a: str, b: str) -> float:
    na, nb = norm_title(a), norm_title(b)
    if not na or not nb:
        return 0.0
    seq = SequenceMatcher(None, na, nb).ratio()
    ta, tb = set(na.split()), set(nb.split())
    jac = len(ta & tb) / len(ta | tb)
    return max(seq, jac)


def surname(name: str) -> str:
    name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    name = re.sub(r"\(.*?\)", "", name).strip()
    if "," in name:  # "Last, First"
        name = name.split(",")[0]
    else:
        name = name.split()[-1] if name.split() else ""
    return re.sub(r"[^a-z]", "", name.lower())


def split_authors(s: str) -> list[str]:
    s = clean(s)
    s = re.sub(r"^Author\(s\):\s*", "", s)
    s = re.sub(r",?\s+and\s+", ", ", s)
    return [a.strip() for a in s.split(",") if a.strip()]


def _mml_local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _mml(e) -> str:
    """MathML element -> plain text with ^{..} / _{..} (same style as arXiv RSS)."""
    t, kids = _mml_local(e.tag), list(e)
    if t in ("mi", "mn", "mo", "ms"):
        return (e.text or "").strip()
    if t == "mtext":
        return e.text or ""
    if t in ("annotation", "annotation-xml", "none", "mprescripts"):
        return ""
    if t == "semantics":
        return _mml(kids[0]) if kids else ""
    if t == "msup" and len(kids) == 2:
        return f"{_mml(kids[0])}^{{{_mml(kids[1])}}}"
    if t == "msub" and len(kids) == 2:
        return f"{_mml(kids[0])}_{{{_mml(kids[1])}}}"
    if t == "msubsup" and len(kids) == 3:
        return f"{_mml(kids[0])}_{{{_mml(kids[1])}}}^{{{_mml(kids[2])}}}"
    if t == "mmultiscripts" and kids:
        names = [_mml_local(k.tag) for k in kids]
        i = names.index("mprescripts") if "mprescripts" in names else len(kids)

        def scripts(pairs):
            out = ""
            for j in range(0, len(pairs) - 1, 2):
                sub, sup = _mml(pairs[j]), _mml(pairs[j + 1])
                out += (f"_{{{sub}}}" if sub else "") + (f"^{{{sup}}}" if sup else "")
            return out
        return scripts(kids[i + 1:]) + _mml(kids[0]) + scripts(kids[1:i])
    if t == "mfrac" and len(kids) == 2:
        return f"({_mml(kids[0])})/({_mml(kids[1])})"
    if t == "msqrt":
        return "√(" + "".join(_mml(k) for k in kids) + ")"
    if t in ("mover", "munder") and len(kids) == 2:
        return _mml(kids[0]) + _mml(kids[1])
    return "".join(_mml(k) for k in kids)


def html_math_to_text(v: str | None) -> str:
    """APS HTML (with inline MathML) -> plain text."""
    def conv(g):
        m = re.sub(r"&(?!(amp|lt|gt|quot|apos|#\d+|#x[0-9a-fA-F]+);)\w+;",
                   lambda x: html.unescape(x.group(0)), g.group(0))
        try:
            return _mml(ET.fromstring(m))
        except ET.ParseError:
            return re.sub(r"<[^>]+>", "", m)
    v = re.sub(r"<math\b.*?</math>", conv, v or "", flags=re.S)
    return clean(v)


def business_days_before(d: dt.date, n: int) -> list[dt.date]:
    out, cur = [], d
    while len(out) < n:
        cur -= dt.timedelta(days=1)
        if cur.weekday() < 5:
            out.append(cur)
    return sorted(out)


def reconstruct_inverted(idx: dict | None) -> str:
    if not idx:
        return ""
    pos = sorted((p, w) for w, ps in idx.items() for p in ps)
    return " ".join(w for _, w in pos)


# -------------------------------------------------------------------------- arXiv
def fetch_arxiv_rss(f: Fetcher, cats: list[str], run_date: dt.date) -> dict:
    url = "https://rss.arxiv.org/rss/" + "+".join(cats)
    r = f.get(url, label="arxiv_rss")
    res: dict = {"source": "arxiv", "categories": cats, "url": url, "items": [], "warnings": []}
    if r is None:
        res["warnings"].append("arXiv RSS fetch failed")
        return res
    root = ET.fromstring(r.content)
    ch = root.find("channel")
    res["pubDate"] = ch.findtext("pubDate")
    res["lastBuildDate"] = ch.findtext("lastBuildDate")
    for it in ch.findall("item"):
        desc = it.findtext("description") or ""
        m = re.search(r"Abstract:\s*(.*)", desc, re.S)
        aid = re.search(r"arXiv:(\S+?)(v\d+)?\s", desc + " ")
        authors = split_authors(it.findtext("dc:creator", namespaces=NS) or "")
        res["items"].append({
            "arxiv_id": aid.group(1) if aid else (it.findtext("link") or "").rsplit("/", 1)[-1],
            "version": aid.group(2) if aid and aid.group(2) else None,
            "announce_type": it.findtext("arxiv:announce_type", namespaces=NS),
            "title": clean(it.findtext("title")),
            "authors": authors,
            "first_author": authors[0] if authors else "",
            "n_authors": len(authors),
            "categories": [c.text for c in it.findall("category")],
            "abstract": clean(m.group(1)) if m else "",
            "abstract_source": "arXiv RSS (full abstract)",
            "link": it.findtext("link"),
        })
    # de-duplicate (a paper can appear under several requested categories)
    seen, uniq = set(), []
    for x in res["items"]:
        if x["arxiv_id"] not in seen:
            seen.add(x["arxiv_id"])
            uniq.append(x)
    res["items"] = uniq
    counts: dict[str, int] = {}
    for x in uniq:
        counts[x["announce_type"]] = counts.get(x["announce_type"], 0) + 1
    res["counts"] = counts

    # freshness
    try:
        pub = dt.datetime.strptime(res["pubDate"], "%a, %d %b %Y %H:%M:%S %z").date()
        res["pubDate_date"] = pub.isoformat()
        if (run_date - pub).days >= 3:
            res["warnings"].append(f"pubDate {pub} is >=3 days before run date (weekend/holiday or stale)")
    except (TypeError, ValueError):
        res["warnings"].append("could not parse pubDate")
    if not uniq:
        res["warnings"].append("0 items in arXiv RSS")
        d = f.get("https://rss.arxiv.org/rss/hep-ph", label="arxiv_rss_diag_hep-ph")
        n = len(ET.fromstring(d.content).find("channel").findall("item")) if d else None
        res["diagnostic_hep-ph_items"] = n
        res["warnings"].append(
            f"diagnostic hep-ph feed: {n} items "
            + ("(arXiv announced nothing across categories - weekend/holiday)" if n == 0 else ""))
    return res


def arxiv_api_lookup(f: Fetcher, ids: list[str]) -> dict[str, dict]:
    """Batch-fetch metadata from the arXiv API (export.arxiv.org)."""
    out: dict[str, dict] = {}
    atom = "{http://www.w3.org/2005/Atom}"
    for i in range(0, len(ids), 50):
        chunk = ids[i:i + 50]
        r = f.get("https://export.arxiv.org/api/query", label="arxiv_api",
                  params={"id_list": ",".join(chunk), "max_results": len(chunk)})
        if r is None:
            continue
        root = ET.fromstring(r.content)
        for e in root.findall(f"{atom}entry"):
            eid = (e.findtext(f"{atom}id") or "").rsplit("/abs/", 1)[-1]
            base = re.sub(r"v\d+$", "", eid)
            if not e.findtext(f"{atom}title"):
                continue
            authors = [a.findtext(f"{atom}name") for a in e.findall(f"{atom}author")]
            out[base] = {
                "title": clean(e.findtext(f"{atom}title")),
                "authors": authors,
                "abstract": clean(e.findtext(f"{atom}summary")),
                "journal_ref": e.findtext("arxiv:journal_ref", namespaces=NS),
                "doi": e.findtext("arxiv:doi", namespaces=NS),
                "published": e.findtext(f"{atom}published"),
            }
    return out


# ---------------------------------------------------------------------------- APS
def fetch_aps(f: Fetcher, journal: str, dates: list[dt.date]) -> dict:
    url = f"https://feeds.aps.org/rss/recent/{journal}.xml"
    res: dict = {"source": journal, "url": url, "date_range": [dates[0].isoformat(), dates[-1].isoformat()],
                 "items": [], "warnings": []}
    r = f.get(url, label=f"aps_{journal}")
    if r is None:
        res["warnings"].append(f"{journal} feed fetch failed")
        return res
    res["last_modified"] = r.headers.get("Last-Modified")
    try:
        lm = dt.datetime.strptime(res["last_modified"], "%a, %d %b %Y %H:%M:%S %Z")
        if dt.datetime.now(dt.timezone.utc).replace(tzinfo=None) - lm > dt.timedelta(hours=30):
            res["warnings"].append(f"feed Last-Modified {res['last_modified']} is >30 h old (stale cache?)")
    except (TypeError, ValueError):
        pass
    root = ET.fromstring(r.content)
    want = {d.isoformat() for d in dates}
    all_dates = []
    for it in root.findall("rss1:item", NS):
        pdate = (it.findtext("prism:publicationDate", namespaces=NS)
                 or it.findtext("dc:date", namespaces=NS) or "")[:10]
        all_dates.append(pdate)
        if pdate not in want:
            continue
        desc_html = it.findtext("rss1:description", namespaces=NS) or ""
        body = re.search(r"<p>(.*?)</p>", html.unescape(desc_html), re.S)
        text = clean(body.group(1)) if body else ""
        authors = split_authors(it.findtext("dc:creator", namespaces=NS) or "")
        res["items"].append({
            "doi": it.findtext("prism:doi", namespaces=NS),
            "title": clean(it.findtext("rss1:title", namespaces=NS)),
            "authors": authors,
            "first_author": authors[0] if authors else "",
            "n_authors": len(authors),
            "citation": it.findtext("dc:source", namespaces=NS),
            "published": pdate,
            "section": it.findtext("prism:section", namespaces=NS),
            "feed_text": text,
            "feed_text_truncated": text.endswith("…") or text.endswith("..."),
        })
    res["feed_total_items"] = len(all_dates)
    if all_dates:
        oldest = min(d for d in all_dates if d)
        res["feed_oldest_date"] = oldest
        if oldest > dates[0].isoformat():
            res["warnings"].append(
                f"feed only reaches back to {oldest}; items before that in the range may be missing")
    counts: dict[str, int] = {}
    for x in res["items"]:
        counts[x["published"]] = counts.get(x["published"], 0) + 1
    res["counts_by_date"] = counts
    return res


# ------------------------------------------------------------- APS Harvest API
def harvest_openaccess(f: Fetcher, journal: str, start: dt.date, end: dt.date) -> dict:
    """Open-access articles of one APS journal published in [start, end] -> {doi: record}.

    Documented unauthenticated use: set=openaccess is required.
    """
    out: dict[str, dict] = {}
    url: str | None = "https://harvest.aps.org/v2/journals/articles"
    params: dict | None = {"set": "openaccess", "journals": journal.upper(), "date": "published",
                           "from": start.isoformat(), "until": end.isoformat(), "per_page": 100}
    pages = 0
    while url and pages < 20:
        r = f.get(url, label=f"harvest_{journal}", params=params)
        if r is None:
            break
        pages += 1
        for a in r.json().get("data", []):
            doi = (a.get("identifiers", {}).get("doi") or a.get("id") or "").lower()
            if doi:
                out[doi] = a
        nxt = re.search(r'<([^>]+)>;\s*rel="next"', r.headers.get("Link", ""))
        url, params = (nxt.group(1), None) if nxt else (None, None)
    return out


def apply_harvest(f: Fetcher, res: dict, key: str, dates: list[dt.date]) -> dict:
    """Fill official abstracts for open-access items of an APS feed result."""
    stat = {"openaccess_found": 0, "matched": 0, "error": None}
    recs = harvest_openaccess(f, key, dates[0], dates[-1])
    if not recs and f.log and f.log[-1].get("label") == f"harvest_{key}" and f.log[-1].get("status") != 200:
        stat["error"] = f"HTTP {f.log[-1].get('status')}"
        res["warnings"].append(f"APS Harvest request failed ({stat['error']}); using the usual fallback")
    stat["openaccess_found"] = len(recs)
    for x in res["items"]:
        a = recs.get((x.get("doi") or "").lower())
        if not a:
            continue
        ab = html_math_to_text((a.get("abstract") or {}).get("value"))
        if ab:
            x["abstract"] = ab
            x["abstract_source"] = "APS Harvest (open access, official abstract)"
            x["open_access"] = True
            stat["matched"] += 1
    return stat


# ------------------------------------------------------------------------ Crossref
def fetch_crossref(f: Fetcher, key: str, issn: str, start: dt.date, end: dt.date) -> dict:
    res: dict = {"source": key, "issn": issn, "date_range": [start.isoformat(), end.isoformat()],
                 "date_basis": "Crossref 'created' (DOI registration, UTC)", "items": [], "warnings": []}
    offset, total = 0, 0
    while True:
        r = f.get("https://api.crossref.org/works", label=f"crossref_{key}", params={
            "filter": f"issn:{issn},from-created-date:{start},until-created-date:{end}",
            "select": "DOI,created,type,title,author",
            "rows": 200, "offset": offset, "sort": "created", "order": "asc"})
        if r is None:
            res["warnings"].append(f"Crossref request failed at offset {offset}")
            break
        msg = r.json()["message"]
        total = msg.get("total-results", 0)
        for w in msg.get("items", []):
            title = clean((w.get("title") or [""])[0])
            authors = [" ".join(filter(None, [a.get("given"), a.get("family")])) for a in w.get("author", [])]
            res["items"].append({
                "doi": w["DOI"], "title": title, "type": w.get("type"),
                "created": w.get("created", {}).get("date-time"),
                "authors": authors, "first_author": authors[0] if authors else "",
                "n_authors": len(authors),
                "is_erratum": bool(re.match(r"(erratum|corrigendum|correction|retraction)", title, re.I)),
            })
        offset += 200
        if offset >= total or offset >= 1000:
            break
    res["total_results"] = total
    if total > 1000:
        res["warnings"].append(f"total_results {total} > 1000; only the first 1000 were fetched")
    return res


# ---------------------------------------------------------------------- enrichment
def enrich(f: Fetcher, items: list[dict], *, only_truncated: bool, limit: int | None) -> dict:
    """DOI -> arXiv ID (OpenAlex) -> abstract (arXiv API); else OpenAlex's abstract index."""
    stats = {"attempted": 0, "arxiv": 0, "openalex": 0, "none": 0, "mismatch": 0}
    targets = [x for x in items if not x.get("abstract")
               and (not only_truncated or x.get("feed_text_truncated", True))]
    if limit is not None:
        targets = targets[:limit]
    pending: dict[str, dict] = {}
    for x in targets:
        stats["attempted"] += 1
        doi = x["doi"]
        x["enrich"] = {"arxiv_id": None, "via": None, "match": None}
        oa_abs = ""
        r = f.get(f"https://api.openalex.org/works/doi:{quote(doi, safe='/')}", label="openalex",
                  params={"select": "id,title,locations,abstract_inverted_index"})
        if r is not None:
            w = r.json()
            for loc in w.get("locations") or []:
                for key in ("landing_page_url", "pdf_url"):
                    m = re.search(r"arxiv\.org/(?:abs|pdf)/([^\s?#v]+(?:\.\d+)?)", loc.get(key) or "")
                    if m:
                        x["enrich"].update(arxiv_id=m.group(1).removesuffix(".pdf"), via="openalex")
                        break
                if x["enrich"]["arxiv_id"]:
                    break
            oa_abs = reconstruct_inverted(w.get("abstract_inverted_index"))
        else:
            x["enrich"]["openalex"] = "not found / error"
        if x["enrich"]["arxiv_id"]:
            pending[x["enrich"]["arxiv_id"]] = x
        x["_oa_abs"] = oa_abs

    meta = arxiv_api_lookup(f, list(pending)) if pending else {}
    for aid, x in pending.items():
        m = meta.get(aid)
        if not m:
            x["enrich"]["match"] = "arXiv API returned nothing"
            continue
        sim = title_similarity(x["title"], m["title"])
        fa_ok = True
        if x.get("first_author") and m["authors"]:
            fa_ok = surname(x["first_author"]) == surname(m["authors"][0])
        x["enrich"].update(arxiv_title=m["title"], title_similarity=round(sim, 3),
                           first_author_match=fa_ok if x.get("first_author") else "n/a",
                           arxiv_journal_ref=m["journal_ref"], arxiv_doi=m["doi"])
        if sim >= 0.6 and fa_ok:
            x["enrich"]["match"] = "match"
            x["abstract"] = m["abstract"]
            x["abstract_source"] = f"arXiv abstract (arXiv:{aid})"
        else:
            x["enrich"]["match"] = "mismatch"
            stats["mismatch"] += 1
    for x in targets:
        oa = x.pop("_oa_abs", "")
        if x.get("abstract"):
            stats["arxiv"] += 1
        elif oa:
            x["abstract"] = oa
            x["abstract_source"] = "OpenAlex (word order reconstructed)"
            stats["openalex"] += 1
        else:
            stats["none"] += 1
            x["abstract_source"] = ("feed text (full; may be editorial blurb)"
                                    if x.get("feed_text") and not x.get("feed_text_truncated")
                                    else "feed text (truncated)" if x.get("feed_text")
                                    else "title only")
    for x in items:
        x.setdefault("abstract_source",
                     "feed text (full; may be editorial blurb)" if x.get("feed_text")
                     and not x.get("feed_text_truncated") else
                     "feed text (truncated)" if x.get("feed_text") else "title only")
    return stats


# -------------------------------------------------------------------------- config
APS_NAMES = {
    "prl": "Physical Review Letters", "prx": "Physical Review X", "prxquantum": "PRX Quantum",
    "pra": "Physical Review A", "prb": "Physical Review B", "prc": "Physical Review C",
    "prd": "Physical Review D", "pre": "Physical Review E", "prresearch": "Physical Review Research",
    "prapplied": "Physical Review Applied", "prmaterials": "Physical Review Materials",
    "prfluids": "Physical Review Fluids", "rmp": "Reviews of Modern Physics",
}
CROSSREF_ALIASES = {
    "plb": ("Physics Letters B", "0370-2693"), "npa": ("Nuclear Physics A", "0375-9474"),
    "npb": ("Nuclear Physics B", "0550-3213"), "epja": ("European Physical Journal A", "1434-6001"),
    "epjc": ("European Physical Journal C", "1434-6044"), "jpg": ("Journal of Physics G", "0954-3899"),
    "ptep": ("Progress of Theoretical and Experimental Physics", "2050-3911"),
    "cpc": ("Chinese Physics C", "1674-1137"),
}
EDITORIAL_BLURB = {"prx", "prxquantum", "rmp"}  # feed text is an editorial blurb, never the abstract
WEEKDAYS = {"mon": 0, "tue": 1, "wed": 2, "thu": 3, "fri": 4, "sat": 5, "sun": 6,
            "月": 0, "火": 1, "水": 2, "木": 3, "金": 4, "土": 5, "日": 6}
DEFAULT_CONFIG = {"arxiv": ["nucl-th", "nucl-ex"], "daily": ["prc"], "daily_days": 2,
                  "weekly": ["prl", "prx", "plb"], "weekly_day": "mon", "author_limit": 10}


def parse_config(path: Path) -> dict:
    """Read `key: value` lines from the first ```config block of interest.md."""
    text = path.read_text(encoding="utf-8")
    m = re.search(r"```config\s*\n(.*?)```", text, re.S)
    if not m:
        raise SystemExit(f"{path}: no ```config block found")
    cfg = dict(DEFAULT_CONFIG)
    for line in m.group(1).splitlines():
        line = line.split("#", 1)[0].strip()
        if not line or ":" not in line:
            continue
        k, v = (x.strip() for x in line.split(":", 1))
        k = k.lower()
        if k in ("arxiv", "daily", "weekly"):
            cfg[k] = [t.strip().lower() for t in re.split(r"[,\s、]+", v) if t.strip() and t.strip() != "-"]
        elif k in ("daily_days", "author_limit"):
            cfg[k] = int(v)
        else:
            cfg[k] = v
    return cfg


def journal_spec(token: str) -> tuple[str, str, str | None]:
    """token -> (kind, display name, issn). kind is 'aps' or 'crossref'."""
    if token in CROSSREF_ALIASES:
        name, issn = CROSSREF_ALIASES[token]
        return "crossref", name, issn
    m = re.fullmatch(r"issn:(\d{4}-\d{3}[\dx])", token)
    if m:
        return "crossref", f"ISSN {m.group(1)}", m.group(1)
    return "aps", APS_NAMES.get(token, token.upper()), None


# -------------------------------------------------------------------------- output
def fmt_authors(authors: list[str], limit: int) -> str:
    """All names when fewer than `limit`, otherwise 'First et al. (N authors)'."""
    if not authors:
        return "(authors not listed)"
    if len(authors) >= limit:
        return f"{authors[0]} et al. ({len(authors)} authors)"
    return ", ".join(authors)


def md_listing(results: dict, run_date: dt.date, weekly: bool, author_limit: int = 10) -> str:
    L = [f"# Paper digest input — run {run_date} (JST){' [weekly]' if weekly else ''}", ""]
    a = results.get("arxiv")
    if a:
        L += [f"## arXiv {'+'.join(a['categories'])}",
              f"pubDate: {a.get('pubDate')} / lastBuildDate: {a.get('lastBuildDate')} / counts: {a.get('counts')}"]
        L += [f"WARNING: {w}" for w in a["warnings"]] + [""]
        for x in a["items"]:
            L.append(f"### [{x['announce_type']}] arXiv:{x['arxiv_id']} — {x['title']}")
            L.append(f"- Authors: {fmt_authors(x['authors'], author_limit)}")
            L.append(f"- Categories: {', '.join(x['categories'])}")
            L.append(f"- Abstract: {x['abstract']}")
            L.append("")
    for key, j in results.items():
        if key == "arxiv":
            continue
        rng = f"range: {j['date_range']}" + (f" ({j['date_basis']})" if j.get("date_basis") else "")
        rng += (f" / total_results: {j.get('total_results')}" if j.get("kind") == "crossref"
                else f" / per-date: {j.get('counts_by_date')}")
        L += [f"## {j.get('name', key)} [{key}, {j.get('role')}]", rng]
        L += [f"WARNING: {w}" for w in j["warnings"]] + [""]
        for x in j["items"]:
            tag = " [ERRATUM]" if x.get("is_erratum") else ""
            L.append(f"### {x['title']}{tag}")
            L.append(f"- Authors: {fmt_authors(x.get('authors') or [], author_limit)}")
            meta = [f"doi:{x['doi']}", x.get("citation") or "", x.get("published") or x.get("created") or "",
                    f"section: {x['section']}" if x.get("section") else ""]
            L.append("- " + " | ".join(m for m in meta if m))
            e = x.get("enrich")
            if e:
                L.append(f"- arXiv: {e.get('arxiv_id')} (via {e.get('via')}, check: {e.get('match')})")
                if e.get("match") == "mismatch":
                    L.append(f"  - NOT USED: arXiv title \"{e.get('arxiv_title')}\" "
                             f"(title sim {e.get('title_similarity')}, first author match {e.get('first_author_match')})")
            src = x.get("abstract_source") or (
                "title only" if not x.get("feed_text") else
                "feed text (truncated)" if x.get("feed_text_truncated") else
                "feed text (full; may be editorial blurb)")
            L.append(f"- Source of text: {src}")
            txt = x.get("abstract") or x.get("feed_text")
            if txt:
                L.append(f"- Text: {txt}")
            L.append("")
    return "\n".join(L)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", help="interest.md with a ```config block (default: built-in nuclear-theory set)")
    ap.add_argument("--date", help="run date YYYY-MM-DD (default: today in Asia/Tokyo)")
    ap.add_argument("--weekly", action="store_true", help="also fetch the weekly journals today")
    ap.add_argument("--no-weekly", action="store_true", help="never fetch the weekly journals")
    ap.add_argument("--only", help="comma list of source keys (arxiv and/or journal codes) to fetch")
    ap.add_argument("--no-enrich", action="store_true")
    ap.add_argument("--no-harvest", action="store_true", help="skip the APS Harvest open-access lookup")
    ap.add_argument("--enrich-limit", type=int, default=None, help="max journal items to enrich per source")
    ap.add_argument("--out", default="out")
    args = ap.parse_args()

    cfg = parse_config(Path(args.config)) if args.config else dict(DEFAULT_CONFIG)
    run_date = dt.date.fromisoformat(args.date) if args.date else dt.datetime.now(JST).date()
    wday = WEEKDAYS.get(str(cfg.get("weekly_day", "mon")).strip().lower()[:3],
                        WEEKDAYS.get(str(cfg.get("weekly_day", "")).strip()[:1], 0))
    weekly = (args.weekly or run_date.weekday() == wday) and not args.no_weekly
    only = set(args.only.split(",")) if args.only else None

    plan: list[tuple[str, str]] = []  # (key, role)
    if cfg["arxiv"]:
        plan.append(("arxiv", "daily"))
    plan += [(j, "daily") for j in cfg["daily"]]
    if weekly:
        plan += [(j, "weekly") for j in cfg["weekly"] if j not in cfg["daily"]]
    if only:
        plan = [p for p in plan if p[0] in only]

    outdir = Path(args.out) / run_date.strftime("%Y%m%d")
    outdir.mkdir(parents=True, exist_ok=True)
    f = Fetcher()
    results: dict = {}
    enrich_stats: dict = {}
    daily_dates = business_days_before(run_date, int(cfg["daily_days"]))
    week = [run_date - dt.timedelta(days=i) for i in range(7, 0, -1)]

    for key, role in plan:
        if key == "arxiv":
            results["arxiv"] = fetch_arxiv_rss(f, cfg["arxiv"], run_date)
            results["arxiv"]["role"] = role
            continue
        dates = daily_dates if role == "daily" else week
        kind, name, issn = journal_spec(key)
        r = (fetch_aps(f, key, dates) if kind == "aps"
             else fetch_crossref(f, key, issn, dates[0], dates[-1]))
        r.update(kind=kind, name=name, role=role, _dates=dates)
        results[key] = r

    harvest_stats: dict = {}
    if not args.no_harvest:
        for key, r in results.items():
            if key != "arxiv" and r.get("kind") == "aps" and r["items"]:
                harvest_stats[key] = apply_harvest(f, r, key, r["_dates"])
    for r in results.values():
        r.pop("_dates", None)

    if not args.no_enrich:
        for key, r in results.items():
            if key == "arxiv":
                continue
            if r["kind"] == "aps":
                enrich_stats[key] = enrich(f, r["items"], only_truncated=key not in EDITORIAL_BLURB,
                                           limit=args.enrich_limit)
            else:
                enrich_stats[key] = enrich(f, [x for x in r["items"] if not x["is_erratum"]],
                                           only_truncated=False, limit=args.enrich_limit)

    for k, v in results.items():
        (outdir / f"{k}.json").write_text(json.dumps(v, ensure_ascii=False, indent=1))
    (outdir / "digest_input.md").write_text(md_listing(results, run_date, weekly, int(cfg["author_limit"])))
    summary = {
        "run_date": run_date.isoformat(), "weekly": weekly, "config": cfg,
        "sources": [k for k, _ in plan],
        "items": {k: len(v["items"]) for k, v in results.items()},
        "warnings": {k: v["warnings"] for k, v in results.items() if v["warnings"]},
        "aps_harvest": harvest_stats,
        "enrichment": enrich_stats,
        "requests": f.log,
    }
    (outdir / "fetch_log.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1))
    failed = [e for e in f.log if e.get("status") != 200]
    print(json.dumps({k: summary[k] for k in ("run_date", "weekly", "sources", "items", "warnings",
                                              "aps_harvest", "enrichment")},
                     ensure_ascii=False, indent=1))
    print(f"requests: {len(f.log)} total, {len(failed)} non-200 -> {outdir}/")
    return 0


if __name__ == "__main__":
    sys.exit(main())
