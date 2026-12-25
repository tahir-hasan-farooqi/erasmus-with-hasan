"""Erasmus with Hasan — Live Official EACEA Catalogue Sync, Biology Classifier & Feed Builder.

Zero-dependency Python 3.10+ engine authored by Tahir Hasan (MSc Molecular & Medical
Biotechnology, University of Verona).

Data Sources (CC BY 4.0 credited):
  1. Official EACEA Erasmus Mundus Catalogue (https://www.eacea.ec.europa.eu/scholarships/erasmus-mundus-catalogue_en)
  2. Official EACEA Catalogue RSS 2.0 Feed (https://www.eacea.ec.europa.eu/node/253/rss_en)
  3. Official Consortium Programme Websites (polite enrichment for description, apply URL & date signals)

Outputs:
  - data/all_catalogue.json         (full official EU catalogue snapshot)
  - data/biotech_programmes.json    (classified Biology/Biotech/Bioinformatics records with provenance)
  - data/changelog.json             (timestamped field-level change diff history)
  - data/stats.json                 (public data-quality & freshness dashboard metrics)
  - feed.xml                        (RSS 2.0 feed of new programmes & detected updates)
  - deadlines.ics                   (iCalendar feed with 60/30/14/7-day & 48h reminders)
  - llms.txt                        (AI/agent-friendly open-data manifest)
"""

from __future__ import annotations

import argparse
import concurrent.futures
import datetime as dt
import hashlib
import html as html_lib
import json
import pathlib
import re
import ssl
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from typing import Any

ROOT = pathlib.Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
SITE_URL = "https://tahir-hasan-farooqi.github.io/erasmus-with-hasan/"
REPO_URL = "https://github.com/tahir-hasan-farooqi/erasmus-with-hasan"
CATALOGUE_URL = "https://www.eacea.ec.europa.eu/scholarships/erasmus-mundus-catalogue_en"
EACEA_RSS_URL = "https://www.eacea.ec.europa.eu/node/253/rss_en"
USER_AGENT = f"Mozilla/5.0 (compatible; ErasmusWithHasan/1.0; +{REPO_URL})"

# Official EACEA facet slugs verified directly from the EU portal
FACET_STUDY = "studies_for_emjmd_studies_for_emjmd_project"
FACET_DURATION = "ects_duration_duration_emjmd"
FACET_YEAR = "years_for_emjmd_selection_year_emjmd"
FACET_COUNTRY = "oe_project_locations_country"

# Official EACEA Field-of-Study labels that strongly correlate with Life Sciences / Biology
BIO_EACEA_FIELDS = {
    "Life Sciences (LIF)",
    "Med (MED)",
    "Agro (AGR)",
    "FOOD",
}
SECONDARY_EACEA_FIELDS = {
    "Environmental and Geosciences (ENV)",
    "Chemistry (CHE)",
    "WATER",
    "AI",
    "Information Science and Engineering (ENG)",
    "Information Technology (IT)",
    "MATER",
}

# Weighted transparent biology & biotechnology taxonomy
SUBDISCIPLINE_RULES: dict[str, list[tuple[str, int]]] = {
    "Biotechnology": [
        (r"\bbiotechnolog\w*\b", 5),
        (r"\bbioengineer\w*\b", 4),
        (r"\bbioprocess\w*\b", 4),
        (r"\bsynthetic\s+biolog\w*\b", 5),
        (r"\bbioscience\w*\b", 3),
        (r"\bferment\w*\b", 3),
        (r"\benzym\w*\b", 3),
        (r"\bbiocatalys\w*\b", 3),
        (r"\bbiomaterial\w*\b", 3),
        (r"\bbioinspired\b", 2),
        (r"\bbiomanufactur\w*\b", 4),
    ],
    "Bioinformatics & AI": [
        (r"\bbioinformatic\w*\b", 5),
        (r"\bcomputational\s+biolog\w*\b", 5),
        (r"\bsystems\s+biolog\w*\b", 5),
        (r"\bbiostatistic\w*\b", 4),
        (r"\bgenomic\s+data\b", 4),
        (r"\bchemoinformatic\w*\b", 3),
        (r"\bmedical\s+imaging\b", 3),
        (r"\bhealth\s+data\b", 3),
        (r"\bbiomedical\s+engineering\b", 3),
        (r"\bprecision\s+medicine\b", 3),
        (r"\bmulti-?omics\b", 4),
    ],
    "Genetics & Molecular": [
        (r"\bgenetic\w*\b", 5),
        (r"\bgenomic\w*\b", 5),
        (r"\bmolecular\s+biolog\w*\b", 5),
        (r"\bcell(?:ular)?\s+biolog\w*\b", 4),
        (r"\bproteomic\w*\b", 4),
        (r"\btranscriptomic\w*\b", 4),
        (r"\bmetabolomic\w*\b", 4),
        (r"\bbiochemistr\w*\b", 4),
        (r"\bmembrane\s+biolog\w*\b", 4),
        (r"\bmicrobiolog\w*\b", 4),
        (r"\bepigenetic\w*\b", 4),
        (r"\bstructural\s+biolog\w*\b", 4),
        (r"\bmolecular\s+life\b", 4),
        (r"\bphenotyp\w*\b", 3),
        (r"\bcrispr\b", 4),
        (r"\bsequencing\b", 3),
    ],
    "Medical & Pharma": [
        (r"\bvaccinolog\w*\b", 5),
        (r"\bimmunolog\w*\b", 4),
        (r"\bvirolog\w*\b", 4),
        (r"\bpharmacolog\w*\b", 4),
        (r"\bpharmaceutic\w*\b", 4),
        (r"\bnanomedicin\w*\b", 4),
        (r"\bbiomedic\w*\b", 4),
        (r"\bneuroscience\w*\b", 4),
        (r"\binfectious\s+disease\w*\b", 4),
        (r"\bone\s+health\b", 4),
        (r"\btranslational\s+medicin\w*\b", 4),
        (r"\binnovative\s+medicin\w*\b", 4),
        (r"\bpublic\s+health\b", 3),
        (r"\bepidemiolog\w*\b", 3),
        (r"\boncolog\w*\b", 4),
        (r"\bcancer\s+biolog\w*\b", 4),
        (r"\btoxicolog\w*\b", 4),
        (r"\bphysiolog\w*\b", 4),
        (r"\bageing\b|\baging\s+biolog\w*\b", 3),
        (r"\bdermatolog\w*\b|\bskin\s+health\b", 3),
        (r"\bdrug\s+delivery\b|\bdrug\s+discovery\b", 4),
        (r"\bclinical\s+research\b|\bexperimental\s+medicin\w*\b", 3),
        (r"\breproductive\s+biolog\w*\b|\bhealth\s+sciences?\b", 3),
    ],
    "Agro, Plant & Food": [
        (r"\bplant\s+breed\w*\b", 5),
        (r"\bplant\s+health\b", 5),
        (r"\bplant\s+science\w*\b|\bplant\s+biolog\w*\b", 5),
        (r"\bbotan\w*\b", 4),
        (r"\bagro-?biotech\w*\b|\bagricultur\w*\b", 4),
        (r"\bagronom\w*\b|\bagroecolog\w*\b", 4),
        (r"\bcrop\s+(?:science|protection|production|breeding)\b", 4),
        (r"\bfood\s+(?:science|innovation|technology|biotech|safety|systems)\b", 4),
        (r"\bnutrition\w*\b", 3),
        (r"\bsoil\s+(?:science|biology|microbiome)\b", 3),
        (r"\bforest\w*\b", 3),
        (r"\banimal\s+(?:breeding|science|biodiversity|health|production)\b", 4),
        (r"\bveterinar\w*\b", 4),
        (r"\binsect\w*\b|\bentomolog\w*\b", 4),
        (r"\bviticultur\w*\b|\boenolog\w*\b|\bwine\b", 3),
        (r"\bhorticultur\w*\b", 3),
    ],
    "Marine & Ecology": [
        (r"\bmarine\s+biotech\w*\b", 5),
        (r"\bmarine\s+biolog\w*\b|\bmarine\s+environment\b|\bmarine\s+ecosystem\w*\b", 4),
        (r"\baquacultur\w*\b|\bfisher\w*\b", 4),
        (r"\bbiodiversit\w*\b", 4),
        (r"\becolog\w*\b", 4),
        (r"\bevolutionary\s+biolog\w*\b", 5),
        (r"\bconservation\s+biolog\w*\b", 4),
        (r"\becotoxicolog\w*\b", 4),
        (r"\bocean\s+(?:science|life|services|ecosystem)\b", 3),
        (r"\btropical\s+biodiversity\b|\blimnolog\w*\b|\bfreshwater\s+ecolog\w*\b", 4),
        (r"\bzoolog\w*\b|\bwildlife\b", 4),
    ],
    "Industrial & Bioeconomy": [
        (r"\bbioeconom\w*\b", 4),
        (r"\bbiobased\b|\bbio-based\b", 4),
        (r"\bbiorefiner\w*\b", 4),
        (r"\bcircular\s+bio\w*\b", 4),
        (r"\bbioenerg\w*\b|\bbiofuel\w*\b", 3),
        (r"\bbiodegrad\w*\b|\bbiopolym\w*\b", 3),
    ],
}

# Weak broad biology indicator (used together with EACEA field or secondary context)
GENERAL_BIO_RE = re.compile(
    r"\b(biolog\w*|life\s+science\w*|living\s+organism\w*|ecosystem\w*|pathogen\w*|microb\w*|clinical|health\s+care|biomarker\w*|therapeut\w*)\b",
    re.I,
)

# Explicit non-biology exclusions when only an ambiguous word (e.g., "marine energy" / "geospatial" without life-science core) appears
NON_BIO_TITLE_RE = re.compile(
    r"\b(hvdc|power\s+systems|renewable\s+energy|offshore\s+wind|geospatial|geo-information|earth\s+observation|coastal\s+and\s+marine\s+engineering|sexology|animation|cinema|film|choreomundus|journalism|translation|philosophy|archaeolog|heritage|history|cartograph|cybersecurity|photonics|robotics|mechatron|quantum|nuclear\s+physics|nuclear\s+engineering|coastal\s+hazards|flood\s+risk|geoinformatics|glaciolog|seismolog|astrophys|space\s+master|tourism|sports?\s+ethics|human\s+rights|migration|peace\s+studies|children'?s\s+literature|architecture|urban\s+studies|economic\s+policies|global\s+markets|law\s+and\s+economics|textile|structural\s+engineering|earthquake|geotechnic|mineral|mining|metallurg|tribolog|hydrology|geology|smart\s+cities|transport|logistics|maritime\s+law|shipping)\b",
    re.I,
)

MONTH_MAP = {
    "jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3, "march": 3,
    "apr": 4, "april": 4, "may": 5, "jun": 6, "june": 6, "jul": 7, "july": 7,
    "aug": 8, "august": 8, "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10, "nov": 11, "november": 11, "dec": 12, "december": 12,
}

# Polite SSL context (falls back cleanly for misconfigured university TLS chains only on read-only public pages)
SSL_STRICT = ssl.create_default_context()
SSL_RELAXED = ssl.create_default_context()
SSL_RELAXED.check_hostname = False
SSL_RELAXED.verify_mode = ssl.CERT_NONE


def http_get(url: str, timeout: int = 20, allow_relaxed_ssl: bool = False) -> tuple[str, str]:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=SSL_STRICT) as resp:
            return resp.geturl(), resp.read().decode("utf-8", errors="replace")
    except (ssl.SSLError, urllib.error.URLError) as exc:
        if allow_relaxed_ssl and ("CERTIFICATE_VERIFY_FAILED" in str(exc) or isinstance(exc, ssl.SSLError)):
            with urllib.request.urlopen(req, timeout=timeout, context=SSL_RELAXED) as resp:
                return resp.geturl(), resp.read().decode("utf-8", errors="replace")
        raise


def strip_html(raw: str, remove_chrome: bool = False) -> str:
    cleaned = re.sub(r"<(script|style|noscript|svg)[^>]*>.*?</\1>", " ", raw, flags=re.S | re.I)
    if remove_chrome:
        cleaned = re.sub(r"<(nav|header|footer|aside)[^>]*>.*?</\1>", " ", cleaned, flags=re.S | re.I)
    cleaned = re.sub(r"<[^>]+>", " ", cleaned)
    cleaned = html_lib.unescape(cleaned)
    return re.sub(r"\s+", " ", cleaned).strip()


def is_clean_summary(text: str) -> bool:
    """Reject scraped navigation bars, skip links, cookie banners, or broken letter-spaced fragments."""
    if not text or len(text) < 48:
        return False
    low = text.lower()
    junk = (
        "skip to", "go to content", "direct access", "navigation", "cookie", "javascript",
        "faqs", "privacy policy", "all rights reserved", "news & events", "erasmus day",
        "newsletter", "researchers featured", "implemented by international consortia",
        "wordpress", "drupal", "just another", "why ", "practical information", "menu",
        " | ", "contact us", "login", "sign in", "subscribe", "403 forbidden", "404",
    )
    if any(j in low for j in junk):
        return False
    # Reject single-letter spaced OCR/span artifacts like "s ustainable o cean"
    if len(re.findall(r"\b[a-zA-Z]\s+[a-z]{3,}", text)) >= 2:
        return False
    # Must look like natural prose (contains at least one verb/preposition or sentence punctuation)
    words = text.split()
    if len(words) < 9:
        return False
    title_case_ratio = sum(1 for w in words if w[:1].isupper()) / len(words)
    if title_case_ratio > 0.58 and "." not in text:
        return False
    return True


def parse_catalogue_cards(doc: str) -> list[dict[str, Any]]:
    cards: list[dict[str, Any]] = []
    for block in doc.split("<article")[1:]:
        block = block.split("</article>", 1)[0]
        m_title = re.search(
            r'class="ecl-content-block__title"[^>]*>.*?<a[^>]+href="([^"]+)"[^>]*>.*?<span[^>]*class="ecl-link__label"[^>]*>(.*?)</span>',
            block,
            re.S | re.I,
        )
        if not m_title:
            continue
        website = html_lib.unescape(m_title.group(1)).strip()
        title = html_lib.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", m_title.group(2)))).strip()
        m_desc = re.search(r'class="ecl-content-block__description"[^>]*>(.*?)</div>', block, re.S | re.I)
        desc_html = m_desc.group(1) if m_desc else ""
        m_proj = re.search(r"https://erasmus-plus\.ec\.europa\.eu/projects/search/details/(\d+)", desc_html)
        proj_id = m_proj.group(1) if m_proj else ""
        proj_url = m_proj.group(0) if m_proj else ""
        desc_text = html_lib.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", desc_html))).strip()
        acronym = desc_text.split(" - Project overview")[0].strip() if " - Project overview" in desc_text else ""
        # Fallback acronym extraction from title prefix like "EMJM - Title" or "PlantHealth - ..."
        if not acronym:
            m_ac = re.match(r"^([A-Za-z0-9+_-]{2,18})\s*[-–—|:]\s+", title)
            if m_ac:
                acronym = m_ac.group(1).strip()
        key = proj_id or hashlib.sha1(f"{title}|{website}".encode("utf-8")).hexdigest()[:10]
        cards.append({
            "id": key,
            "project_id": proj_id,
            "acronym": acronym,
            "title": title,
            "website": website,
            "project_url": proj_url,
            "eacea_fields": [],
            "countries": [],
            "universities": [],
            "duration": "",
            "duration_months": None,
            "ects": None,
            "selection_year": None,
            "eacea_pub_date": None,
        })
    return cards


def parse_select_options(doc: str, field_prefix: str) -> list[tuple[str, str]]:
    m = re.search(rf'name="{re.escape(field_prefix)}[^"]*"[^>]*>(.*?)</select>', doc, re.S | re.I)
    if not m:
        return []
    opts = re.findall(r'<option[^>]+value="([^"]+)"[^>]*>([^<]+)</option>', m.group(1), re.I)
    return [(html_lib.unescape(v).strip(), html_lib.unescape(l).strip()) for v, l in opts if v.strip()]


def fetch_paginated_cards(base_query_url: str, max_pages: int = 16) -> list[dict[str, Any]]:
    all_items: list[dict[str, Any]] = []
    seen: set[str] = set()
    sep = "&" if "?" in base_query_url else "?"
    for page in range(max_pages):
        url = base_query_url if page == 0 else f"{base_query_url}{sep}page={page}"
        _, doc = http_get(url, timeout=25)
        cards = parse_catalogue_cards(doc)
        if not cards:
            break
        added = 0
        for c in cards:
            if c["id"] not in seen:
                seen.add(c["id"])
                all_items.append(c)
                added += 1
        if len(cards) < 20 or added == 0:
            break
    return all_items


def fetch_eacea_rss() -> dict[str, dict[str, Any]]:
    """Fetch official EACEA RSS feed to get exact pubDate & partner universities for recent cohorts."""
    out: dict[str, dict[str, Any]] = {}
    try:
        _, xml_text = http_get(EACEA_RSS_URL, timeout=25)
        root = ET.fromstring(xml_text)
        skip_cats = {
            "European Education and Culture Executive Agency",
            "Eramus Mundus catalogue",
            "Erasmus Mundus catalogue",
            "education grant",
            "student mobility",
            "educational exchange",
        }
        for item in root.findall("./channel/item"):
            desc = item.findtext("description") or ""
            m_pid = re.search(r"projects/search/details/(\d+)", desc)
            if not m_pid:
                continue
            pid = m_pid.group(1)
            pub_date = (item.findtext("pubDate") or "").strip()
            cats = [(c.text or "").strip() for c in item.findall("category") if (c.text or "").strip()]
            univs: list[str] = []
            for cat in cats:
                if cat in skip_cats:
                    continue
                if re.fullmatch(r"20\d{2}", cat):
                    continue
                if "ECTS" in cat or "months" in cat:
                    continue
                if re.search(r"\([A-Z]{2,4}\)$", cat) or cat in {"Humanities", "AI", "FOOD", "WATER", "MATER", "ENER", "MECH", "ARCH", "SPACE", "SOUND", "QUANTIC", "NUCL", "ELECTR"}:
                    continue
                # Partner university names in EACEA RSS are uppercase institutional names
                if len(cat) >= 4 and (cat.isupper() or "UNIVERSIT" in cat.upper() or "INSTITUT" in cat.upper() or "ECOLE" in cat.upper() or "COLLEGE" in cat.upper()):
                    univs.append(cat.title())
            out[pid] = {"pub_date": pub_date, "universities": sorted(set(univs))}
    except Exception:
        pass
    return out


def fetch_full_eacea_catalogue() -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Crawl all active programmes + official Duration, Year, Field-of-Study & Country facets from EACEA."""
    _, doc0 = http_get(CATALOGUE_URL, timeout=25)
    m_updated = re.search(r"(?:Last update|Page last updated|Updated)[^0-9]{0,20}(\d{1,2}\s+[A-Za-z]+\s+20\d{2})", doc0, re.I)
    eacea_last_updated = m_updated.group(1).strip() if m_updated else None

    # 1. Fetch all active cards across all pages
    cards0 = parse_catalogue_cards(doc0)
    by_id: dict[str, dict[str, Any]] = {c["id"]: c for c in cards0}
    for page in range(1, 18):
        _, docp = http_get(f"{CATALOGUE_URL}?page={page}", timeout=25)
        cp = parse_catalogue_cards(docp)
        if not cp:
            break
        for c in cp:
            by_id.setdefault(c["id"], c)
        if len(cp) < 20:
            break

    # 2. Extract official facet options from page 0
    study_opts = parse_select_options(doc0, "open_vocabularies_studies_for_emjmd")
    duration_opts = parse_select_options(doc0, "open_vocabularies_ects_duration")
    year_opts = parse_select_options(doc0, "open_vocabularies_years_for_emjmd")
    country_opts = parse_select_options(doc0, "oe_project_locations_country")

    # 3. Fetch official facets in parallel (polite 6 workers)
    tasks: list[tuple[str, str, str, str]] = []
    for val, label in duration_opts:
        tasks.append(("duration", val, label, f"{CATALOGUE_URL}?f%5B0%5D={FACET_DURATION}%3A{urllib.parse.quote(val)}"))
    for val, label in year_opts:
        tasks.append(("year", val, label, f"{CATALOGUE_URL}?f%5B0%5D={FACET_YEAR}%3A{urllib.parse.quote(val)}"))
    for val, label in study_opts:
        tasks.append(("study", val, label, f"{CATALOGUE_URL}?f%5B0%5D={FACET_STUDY}%3A{urllib.parse.quote(val)}"))
    for val, label in country_opts:
        tasks.append(("country", val, label, f"{CATALOGUE_URL}?f%5B0%5D={FACET_COUNTRY}%3A{urllib.parse.quote(val)}"))

    def _run_facet(task: tuple[str, str, str, str]) -> tuple[str, str, str, list[str]]:
        kind, val, label, url = task
        for attempt in range(2):
            try:
                items = fetch_paginated_cards(url, max_pages=12)
                return kind, val, label, [it["id"] for it in items]
            except Exception:
                time.sleep(0.4 * (attempt + 1))
        return kind, val, label, []

    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        for kind, val, label, ids in pool.map(_run_facet, tasks):
            for pid in ids:
                rec = by_id.get(pid)
                if not rec:
                    continue
                if kind == "duration":
                    rec["duration"] = label
                    mm = re.search(r"(\d+)\s*months", label, re.I)
                    me = re.search(r"(\d+)\s*ECTS", label, re.I)
                    if mm:
                        rec["duration_months"] = int(mm.group(1))
                    if me:
                        rec["ects"] = int(me.group(1))
                elif kind == "year" and label.isdigit():
                    yr = int(label)
                    if rec["selection_year"] is None or yr > rec["selection_year"]:
                        rec["selection_year"] = yr
                elif kind == "study":
                    if label not in rec["eacea_fields"]:
                        rec["eacea_fields"].append(label)
                elif kind == "country":
                    if label not in rec["countries"]:
                        rec["countries"].append(label)

    # 4. Merge official EACEA RSS feed metadata (pubDate + partner universities)
    rss_meta = fetch_eacea_rss()
    for pid, meta in rss_meta.items():
        rec = by_id.get(pid)
        if rec:
            rec["eacea_pub_date"] = meta["pub_date"]
            if meta["universities"]:
                rec["universities"] = meta["universities"]

    programmes = sorted(
        by_id.values(),
        key=lambda x: (-(x["selection_year"] or 0), x["title"].lower()),
    )
    for p in programmes:
        p["eacea_fields"].sort()
        p["countries"].sort()

    meta_info = {
        "catalogue_total": len(programmes),
        "eacea_last_updated": eacea_last_updated,
        "rss_items_merged": len(rss_meta),
        "study_facets_scanned": len(study_opts),
        "country_facets_scanned": len(country_opts),
    }
    return programmes, meta_info


def classify_biology_relevance(prog: dict[str, Any], extra_text: str = "") -> dict[str, Any]:
    """Transparent multi-layer classifier scoring Biotechnology, Biology & Bioinformatics relevance."""
    title_ac = f"{prog.get('title', '')} {prog.get('acronym', '')}"
    full_text = f"{title_ac} {extra_text}"
    eacea_fields = set(prog.get("eacea_fields", []))

    sub_scores: dict[str, int] = {}
    matched_terms: list[str] = []

    for sub, patterns in SUBDISCIPLINE_RULES.items():
        score = 0
        for pat, weight in patterns:
            if re.search(pat, title_ac, re.I):
                score += weight * 2
                m = re.search(pat, title_ac, re.I)
                if m:
                    matched_terms.append(m.group(0).lower())
            elif extra_text and re.search(pat, extra_text, re.I):
                score += weight
                m = re.search(pat, extra_text, re.I)
                if m:
                    matched_terms.append(m.group(0).lower())
        if score > 0:
            sub_scores[sub] = score

    total_score = sum(sub_scores.values())
    has_primary_eacea = bool(eacea_fields & BIO_EACEA_FIELDS)
    if has_primary_eacea:
        total_score += 5
    if GENERAL_BIO_RE.search(full_text):
        total_score += 2
        m_gen = GENERAL_BIO_RE.search(full_text)
        if m_gen:
            matched_terms.append(m_gen.group(0).lower())

    # Guard against pure non-biology engineering/humanities false positives
    if NON_BIO_TITLE_RE.search(title_ac) and not has_primary_eacea and total_score < 12:
        total_score = 0
        sub_scores = {}

    subdisciplines = [k for k, v in sorted(sub_scores.items(), key=lambda kv: (-kv[1], kv[0])) if v >= 3]
    if not subdisciplines and has_primary_eacea:
        if "Med (MED)" in eacea_fields:
            subdisciplines = ["Medical & Pharma"]
        elif "Agro (AGR)" in eacea_fields or "FOOD" in eacea_fields:
            subdisciplines = ["Agro, Plant & Food"]
        else:
            subdisciplines = ["Biotechnology"]

    # Determine dominant research track
    comp_score = sub_scores.get("Bioinformatics & AI", 0)
    wet_score = sub_scores.get("Biotechnology", 0) + sub_scores.get("Genetics & Molecular", 0) + sub_scores.get("Medical & Pharma", 0)
    field_score = sub_scores.get("Marine & Ecology", 0) + sub_scores.get("Agro, Plant & Food", 0)
    if comp_score >= 6 and wet_score >= 4:
        track = "Mixed (Wet-Lab + Computational)"
    elif comp_score >= 6:
        track = "Computational & Data"
    elif wet_score >= field_score and wet_score > 0:
        track = "Wet-Lab & Molecular"
    elif field_score > 0:
        track = "Field, Agro & Marine"
    else:
        track = "Interdisciplinary Life Sciences"

    is_relevant = has_primary_eacea or total_score >= 6
    return {
        "is_relevant": is_relevant,
        "score": total_score,
        "subdisciplines": subdisciplines[:4],
        "matched_keywords": sorted(set(matched_terms))[:12],
        "track_type": track,
    }


def extract_dates_from_text(text: str, source_url: str, ref_year: int) -> list[dict[str, str]]:
    """Extract verified calendar dates near deadline/application keywords with exact source snippet."""
    found: list[dict[str, str]] = []
    seen_iso: set[str] = set()
    kw_re = re.compile(
        r"(?:deadline|closing\s+date|closes?|apply\s+by|application\s+(?:deadline|period|window|closes?)|submission\s+deadline|scholarship\s+deadline|intake\s+202[6-9]|self-?funded\s+deadline)",
        re.I,
    )
    # Match both "15 January 2027", "15 Jan. 2027", "January 15, 2027", and "2027-01-15"
    date_pats = [
        re.compile(r"\b(\d{1,2})(?:st|nd|rd|th)?\s+(Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:t|tember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\.?\s*,?\s+(202[5-9])\b", re.I),
        re.compile(r"\b(Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:t|tember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\.?\s+(\d{1,2})(?:st|nd|rd|th)?\s*,?\s+(202[5-9])\b", re.I),
        re.compile(r"\b(202[5-9])-(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])\b"),
    ]

    for m_kw in kw_re.finditer(text):
        start = max(0, m_kw.start() - 120)
        end = min(len(text), m_kw.end() + 220)
        window = text[start:end]
        for idx, pat in enumerate(date_pats):
            for md in pat.finditer(window):
                try:
                    if idx == 0:
                        day, mon_s, yr = int(md.group(1)), md.group(2).lower(), int(md.group(3))
                        mon = MONTH_MAP[mon_s]
                    elif idx == 1:
                        mon_s, day, yr = md.group(1).lower(), int(md.group(2)), int(md.group(3))
                        mon = MONTH_MAP[mon_s]
                    else:
                        yr, mon, day = int(md.group(1)), int(md.group(2)), int(md.group(3))
                    d_obj = dt.date(yr, mon, day)
                except (ValueError, KeyError):
                    continue
                if yr < ref_year - 1 or yr > ref_year + 2:
                    continue
                iso = d_obj.isoformat()
                if iso in seen_iso:
                    continue
                seen_iso.add(iso)
                before_clause = re.split(r"[.!?;]\s+", window[: md.start()])[-1]
                after_clause = re.split(r"[.!?;]\s+", window[md.start() :])[0]
                local_ctx = f"{before_clause} {after_clause}".lower()
                # Check immediate phrase around the date first so "15 March 2027 for scholarship and 15 May 2027 for self-funded" splits cleanly!
                near_before = window[max(0, md.start() - 55) : md.start()].lower()
                near_after = window[md.end() : min(len(window), md.end() + 55)].lower()
                sf_tokens = ("self-funded", "self funded", "without scholarship", "fee-paying", "fee paying")
                sch_tokens = ("erasmus mundus scholarship", "emjm scholarship", "scholarship applicant", "scholarship deadline", "1st call", "first call")
                if any(t in near_before or t in near_after for t in sch_tokens):
                    kind = "scholarship"
                elif any(t in near_before or t in near_after for t in sf_tokens):
                    kind = "self_funded"
                elif any(t in local_ctx for t in sf_tokens) and not any(t in local_ctx for t in sch_tokens):
                    kind = "self_funded"
                else:
                    kind = "scholarship"
                quote = re.sub(r"\s+", " ", f"{before_clause}{after_clause}").strip()[:200]
                found.append({
                    "date": iso,
                    "kind": kind,
                    "source_url": source_url,
                    "quote": quote,
                })
    return sorted(found, key=lambda x: x["date"])


def enrich_programme_website(prog: dict[str, Any], today: dt.date) -> dict[str, Any]:
    """Politely fetch official consortium homepage + apply/scholarship subpage for live signals."""
    website = prog.get("website", "")
    enrichment: dict[str, Any] = {
        "site_reachable": False,
        "resolved_url": website,
        "apply_url": website,
        "summary": "",
        "extracted_text": "",
        "detected_dates": [],
        "scholarship_deadline": None,
        "selffunded_deadline": None,
        "deadline_source_url": None,
        "deadline_quote": None,
        "scholarship_signal": "check_website",
        "site_fingerprint": None,
    }
    if not website or not website.startswith("http"):
        return enrichment

    try:
        final_url, home_html = http_get(website, timeout=14, allow_relaxed_ssl=True)
        enrichment["site_reachable"] = True
        enrichment["resolved_url"] = final_url
        enrichment["apply_url"] = final_url
    except Exception:
        return enrichment

    # Meta description + title + body text
    m_meta = re.search(
        r'<meta[^>]+name=["\'](?:description|og:description)["\'][^>]+content=["\']([^"\']+)["\']',
        home_html,
        re.I,
    ) or re.search(
        r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+name=["\'](?:description|og:description)["\']',
        home_html,
        re.I,
    )
    meta_desc = re.sub(r"\s+", " ", html_lib.unescape(m_meta.group(1))).strip() if m_meta else ""
    home_text = strip_html(home_html)
    body_only_html = re.sub(r"<(nav|header|footer|aside)[^>]*>.*?</\1>", " ", home_html, flags=re.S | re.I)

    # Pick cleanest concise summary from meta description or main content paragraphs (never nav bars)
    summary = meta_desc if is_clean_summary(meta_desc) else ""
    if not summary:
        paras = re.findall(r"<p[^>]*>(.*?)</p>", body_only_html, re.S | re.I)
        bio_hint = re.compile(r"\b(master|programme|program|degree|students|joint|biolog|biotech|health|medicine|science|ecology|food|plant|marine|research|university|consortium)\b", re.I)
        candidates_p: list[tuple[int, str]] = []
        for p in paras:
            pt = strip_html(p)
            if 55 <= len(pt) <= 360 and is_clean_summary(pt):
                rank = 2 if bio_hint.search(pt) else 1
                candidates_p.append((rank, pt))
        if candidates_p:
            candidates_p.sort(key=lambda x: (-x[0], abs(len(x[1]) - 180)))
            summary = candidates_p[0][1]
    enrichment["summary"] = summary[:260]
    enrichment["extracted_text"] = (meta_desc + " " + home_text[:3500]).strip()

    # Discover best apply / admission / scholarship subpage link on same domain
    base_host = urllib.parse.urlparse(final_url).netloc.lower()
    subpage_candidates: list[tuple[int, str]] = []
    for m_a in re.finditer(r'<a[^>]+href=["\']([^"\'#]+)["\'][^>]*>(.*?)</a>', home_html, re.S | re.I):
        href = html_lib.unescape(m_a.group(1)).strip()
        label = strip_html(m_a.group(2)).lower()
        if not href or href.startswith(("mailto:", "tel:", "javascript:")):
            continue
        full = urllib.parse.urljoin(final_url, href)
        parsed = urllib.parse.urlparse(full)
        if parsed.scheme not in ("http", "https") or parsed.netloc.lower() != base_host:
            continue
        if parsed.path.lower().endswith((".pdf", ".jpg", ".png", ".zip", ".docx")):
            continue
        combo = (parsed.path + " " + label).lower()
        score = 0
        if any(k in combo for k in ("apply", "application", "admission", "how-to-apply")):
            score += 4
        if any(k in combo for k in ("deadline", "calendar", "schedule", "intake")):
            score += 3
        if any(k in combo for k in ("scholarship", "funding", "fees", "grant")):
            score += 2
        if score >= 3 and full.rstrip("/") != final_url.rstrip("/"):
            subpage_candidates.append((score, full))

    subpage_candidates.sort(key=lambda x: (-x[0], len(x[1])))
    best_subpages: list[str] = []
    for _, u in subpage_candidates:
        if u not in best_subpages:
            best_subpages.append(u)
        if len(best_subpages) >= 2:
            break

    if best_subpages:
        enrichment["apply_url"] = best_subpages[0]

    # Collect date & funding signals across homepage + up to 2 apply/scholarship subpages
    combined_for_hash = home_text[:2500]
    all_dates = extract_dates_from_text(home_text, final_url, today.year)
    combined_signal_text = home_text.lower()

    for sub_u in best_subpages:
        try:
            sub_final, sub_html = http_get(sub_u, timeout=12, allow_relaxed_ssl=True)
            sub_txt = strip_html(sub_html)
            combined_for_hash += " " + sub_txt[:2500]
            combined_signal_text += " " + sub_txt.lower()
            all_dates.extend(extract_dates_from_text(sub_txt, sub_final, today.year))
        except Exception:
            continue

    enrichment["site_fingerprint"] = hashlib.sha256(combined_for_hash.encode("utf-8", errors="ignore")).hexdigest()[:16]

    # Detect honest scholarship availability signal
    if re.search(r"no\s+(?:erasmus\s+mundus\s+)?scholarships?\s+(?:are\s+|will\s+be\s+)?available|self-?funded\s+only|without\s+emjm\s+scholarship", combined_signal_text):
        enrichment["scholarship_signal"] = "self_funded_only"
    elif re.search(r"1[,.]?400\s*(?:€|eur|euros?)|erasmus\s+mundus\s+scholarship|emjm\s+scholarship|full\s+scholarship", combined_signal_text):
        enrichment["scholarship_signal"] = "mentioned_on_site"

    # Deduplicate dates and pick nearest future (or most recent current-cycle) scholarship & self-funded deadlines
    dedup: dict[str, dict[str, str]] = {}
    for item in all_dates:
        dedup.setdefault(f"{item['kind']}|{item['date']}", item)
    sorted_dates = sorted(dedup.values(), key=lambda x: x["date"])
    enrichment["detected_dates"] = sorted_dates[:8]

    sch_dates = [d for d in sorted_dates if d["kind"] == "scholarship"]
    sf_dates = [d for d in sorted_dates if d["kind"] == "self_funded"]

    def pick_best(dlist: list[dict[str, str]]) -> dict[str, str] | None:
        future = [d for d in dlist if d["date"] >= today.isoformat()]
        if future:
            return future[0]
        recent = [d for d in dlist if d["date"] >= (today - dt.timedelta(days=180)).isoformat()]
        return recent[-1] if recent else None

    best_sch = pick_best(sch_dates)
    best_sf = pick_best(sf_dates)
    if best_sch:
        enrichment["scholarship_deadline"] = best_sch["date"]
        enrichment["deadline_source_url"] = best_sch["source_url"]
        enrichment["deadline_quote"] = best_sch["quote"]
    if best_sf:
        enrichment["selffunded_deadline"] = best_sf["date"]
        if not enrichment["deadline_source_url"]:
            enrichment["deadline_source_url"] = best_sf["source_url"]
            enrichment["deadline_quote"] = best_sf["quote"]

    return enrichment


def compute_funding_and_lifecycle(prog: dict[str, Any], enrichment: dict[str, Any], today: dt.date) -> dict[str, Any]:
    """Compute official EMJM lifecycle window & EU €1,400/month unit grant transparently."""
    sel_year = prog.get("selection_year")
    months = prog.get("duration_months") or 24
    # EU EMJM projects run ~6 years (4 annual student intakes starting year+1)
    est_expiry_year = (sel_year + 6) if sel_year else None
    is_new_cohort = bool(sel_year and sel_year >= today.year)

    signal = enrichment.get("scholarship_signal", "check_website")
    if sel_year and sel_year <= today.year - 6:
        funding_status = "verify_renewal"
        funding_label = "Verify Scholarship Renewal"
    elif signal == "self_funded_only":
        funding_status = "self_funded_only"
        funding_label = "Self-Funded Only (Check Site)"
    elif signal == "mentioned_on_site" and (sel_year is None or sel_year >= today.year - 4):
        funding_status = "scholarship_mentioned"
        funding_label = "EMJM Scholarship (Confirm Intake)"
    else:
        funding_status = "check_website"
        funding_label = "Check Official Site"

    return {
        "status": funding_status,
        "label": funding_label,
        "eu_monthly_eur": 1400,
        "eu_total_eur": 1400 * min(24, months),
        "tuition_waived_if_awarded": True,
        "selection_year": sel_year,
        "estimated_funding_end_year": est_expiry_year,
        "is_new_cohort": is_new_cohort,
    }


def compute_diff(old_list: list[dict[str, Any]], new_list: list[dict[str, Any]], now_iso: str) -> list[dict[str, Any]]:
    """Produce precise field-level diff entries between previous and new snapshots."""
    old_map = {p["id"]: p for p in old_list}
    new_map = {p["id"]: p for p in new_list}
    events: list[dict[str, Any]] = []

    for pid, p in new_map.items():
        if pid not in old_map:
            events.append({
                "timestamp": now_iso,
                "type": "ADDED",
                "programme_id": pid,
                "acronym": p.get("acronym") or p["title"][:24],
                "title": p["title"],
                "url": p["website"],
                "detail": f"Added to Erasmus with Hasan ({', '.join(p.get('subdisciplines', []))}; EACEA cohort {p.get('selection_year') or 'N/A'}).",
            })
        else:
            prev = old_map[pid]
            changes: list[str] = []
            if prev.get("scholarship_deadline") != p.get("scholarship_deadline"):
                changes.append(f"Scholarship deadline: {prev.get('scholarship_deadline') or 'None'} → {p.get('scholarship_deadline') or 'None'}")
            if prev.get("selffunded_deadline") != p.get("selffunded_deadline"):
                changes.append(f"Self-funded deadline: {prev.get('selffunded_deadline') or 'None'} → {p.get('selffunded_deadline') or 'None'}")
            if prev.get("website") != p.get("website"):
                changes.append(f"Website updated: {prev.get('website')} → {p.get('website')}")
            if prev.get("selection_year") != p.get("selection_year"):
                changes.append(f"EACEA Selection Year: {prev.get('selection_year')} → {p.get('selection_year')}")
            if sorted(prev.get("countries", [])) != sorted(p.get("countries", [])):
                changes.append("Participating countries updated")
            if prev.get("funding", {}).get("status") != p.get("funding", {}).get("status"):
                changes.append(f"Funding status: {prev.get('funding', {}).get('label')} → {p.get('funding', {}).get('label')}")
            if changes:
                ev_type = "DEADLINE_UPDATED" if any("deadline" in c.lower() for c in changes) else "METADATA_UPDATED"
                events.append({
                    "timestamp": now_iso,
                    "type": ev_type,
                    "programme_id": pid,
                    "acronym": p.get("acronym") or p["title"][:24],
                    "title": p["title"],
                    "url": p["website"],
                    "detail": " · ".join(changes),
                })

    for pid, prev in old_map.items():
        if pid not in new_map:
            events.append({
                "timestamp": now_iso,
                "type": "REMOVED",
                "programme_id": pid,
                "acronym": prev.get("acronym") or prev["title"][:24],
                "title": prev["title"],
                "url": prev["website"],
                "detail": "No longer listed in active official EACEA Erasmus Mundus catalogue.",
            })
    return events


def write_rss_feed(programmes: list[dict[str, Any]], changelog: list[dict[str, Any]], now_utc: dt.datetime) -> None:
    """Generate valid RSS 2.0 feed (feed.xml) combining latest changelog diffs and newest bio cohorts."""
    pub_rfc = now_utc.strftime("%a, %d %b %Y %H:%M:%S +0000")
    rss = ET.Element("rss", {"version": "2.0", "xmlns:atom": "http://www.w3.org/2005/Atom"})
    ch = ET.SubElement(rss, "channel")
    ET.SubElement(ch, "title").text = "Erasmus with Hasan — Biology, Biotechnology & Bioinformatics EMJM Radar"
    ET.SubElement(ch, "link").text = SITE_URL
    ET.SubElement(ch, "atom:link", {"href": f"{SITE_URL}feed.xml", "rel": "self", "type": "application/rss+xml"})
    ET.SubElement(ch, "description").text = (
        "Live automated change alerts, new cohorts, and verified official links for Biology, Biotechnology, "
        "Bioinformatics, Genetics, Medical, Agro, and Marine Erasmus Mundus Joint Masters — curated by Tahir Hasan."
    )
    ET.SubElement(ch, "language").text = "en"
    ET.SubElement(ch, "lastBuildDate").text = pub_rfc

    # Include up to 25 recent changelog events first, then top newest cohorts if changelog is small
    feed_entries: list[tuple[str, str, str, str, str]] = []
    for ev in changelog[:25]:
        tag = ev["type"].replace("_", " ")
        title = f"[{tag}] {ev['acronym']} — {ev['title']}"
        link = ev.get("url") or SITE_URL
        guid = f"erasmus-with-hasan:{ev['type']}:{ev['programme_id']}:{ev['timestamp'][:10]}"
        desc = f"{ev['detail']} | View full provenance & deadlines at {SITE_URL}"
        feed_entries.append((title, link, guid, desc, pub_rfc))

    if len(feed_entries) < 15:
        for p in programmes[:15]:
            title = f"[COHORT {p.get('selection_year') or 'EMJM'}] {p.get('acronym') or 'EMJM'} — {p['title']}"
            link = p.get("website") or SITE_URL
            guid = f"erasmus-with-hasan:prog:{p['id']}"
            dl = p.get("scholarship_deadline") or "Verify on official site"
            desc = (
                f"Subdisciplines: {', '.join(p.get('subdisciplines', []))} | "
                f"Countries: {', '.join(p.get('countries', [])[:6])} | "
                f"Duration: {p.get('duration') or '24m/120 ECTS'} | "
                f"Detected scholarship deadline: {dl}."
            )
            feed_entries.append((title, link, guid, desc, pub_rfc))

    for title, link, guid, desc, pdate in feed_entries[:30]:
        it = ET.SubElement(ch, "item")
        ET.SubElement(it, "title").text = title
        ET.SubElement(it, "link").text = link
        ET.SubElement(it, "guid", {"isPermaLink": "false"}).text = guid
        ET.SubElement(it, "description").text = desc
        ET.SubElement(it, "pubDate").text = pdate

    ET.indent(rss, space="  ")
    xml_bytes = ET.tostring(rss, encoding="utf-8", xml_declaration=True)
    (ROOT / "feed.xml").write_bytes(xml_bytes + b"\n")


def write_ics_calendar(programmes: list[dict[str, Any]], now_utc: dt.datetime) -> None:
    """Generate RFC 5545 iCalendar (deadlines.ics) with 60/30/14/7-day & 48h reminders for detected deadlines."""
    stamp = now_utc.strftime("%Y%m%dT%H%M%SZ")
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//Tahir Hasan//Erasmus with Hasan 1.0//EN",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        "X-WR-CALNAME:Erasmus with Hasan — Bio & Biotech Deadlines",
        "X-WR-CALDESC:Verified & auto-detected Erasmus Mundus Biology/Biotech deadlines (always confirm on official site).",
    ]
    for p in programmes:
        dl = p.get("scholarship_deadline")
        if not dl or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", dl):
            continue
        ymd = dl.replace("-", "")
        ac = (p.get("acronym") or "EMJM").replace(",", " ")
        title = p["title"].replace(",", " ").replace(";", " ")
        lines.extend([
            "BEGIN:VEVENT",
            f"UID:ewh-{p['id']}-{ymd}@tahir-hasan-farooqi.github.io",
            f"DTSTAMP:{stamp}",
            f"DTSTART;VALUE=DATE:{ymd}",
            f"SUMMARY:{ac} Scholarship Deadline — {title[:80]}",
            f"DESCRIPTION:Verify final hour & timezone on official website: {p.get('apply_url') or p['website']}",
            f"URL:{p.get('apply_url') or p['website']}",
        ])
        for days, label in ((60, "60 days: start documents"), (30, "30 days: remind referees"), (14, "14 days: check letters"), (7, "7 days: final check"), (2, "48 hours: submit application")):
            lines.extend([
                "BEGIN:VALARM",
                "ACTION:DISPLAY",
                f"TRIGGER:-P{days}D",
                f"DESCRIPTION:{ac} ({label})",
                "END:VALARM",
            ])
        lines.append("END:VEVENT")
    lines.append("END:VCALENDAR")
    (ROOT / "deadlines.ics").write_text("\r\n".join(lines) + "\r\n", encoding="utf-8")


def write_llms_txt(stats: dict[str, Any], programmes: list[dict[str, Any]]) -> None:
    lines = [
        "# Erasmus with Hasan",
        "",
        "> Independent open-data tracker for official EU Erasmus Mundus Joint Masters in Biology, Biotechnology, Bioinformatics, Genetics, Molecular Biology, Medical/Pharma, Agro/Plant, and Marine Life Sciences.",
        f"> Maintained by Tahir Hasan (MSc Molecular & Medical Biotechnology, University of Verona). Live site: {SITE_URL}",
        "",
        "## Live Open Data Endpoints",
        f"- Bio & Life-Sciences Dataset (JSON): {SITE_URL}data/biotech_programmes.json",
        f"- Full Official EU Catalogue Snapshot (JSON): {SITE_URL}data/all_catalogue.json",
        f"- Field-Level Change Log (JSON): {SITE_URL}data/changelog.json",
        f"- Data Quality & Freshness Metrics (JSON): {SITE_URL}data/stats.json",
        f"- RSS 2.0 Change Alerts Feed: {SITE_URL}feed.xml",
        f"- iCalendar Deadline Reminders (.ics): {SITE_URL}deadlines.ics",
        "",
        "## Snapshot Summary",
        f"- Last synced (UTC): {stats['last_sync_utc']}",
        f"- Official EU EACEA catalogue scanned: {stats['catalogue_total']} programmes",
        f"- Life-Sciences & Biotechnology programmes tracked: {stats['bio_total']} programmes",
        f"- Official source: {CATALOGUE_URL} (CC BY 4.0 EU attribution)",
        "",
        "## Tracked Programmes",
    ]
    for p in programmes:
        ac = p.get("acronym") or p["id"]
        lines.append(
            f"- {ac} — {p['title']} | Cohort {p.get('selection_year') or 'N/A'} | "
            f"{', '.join(p.get('subdisciplines', []))} | {p['website']}"
        )
    (ROOT / "llms.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")


def run_sync(skip_websites: bool = False) -> dict[str, Any]:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    now_utc = dt.datetime.now(dt.timezone.utc)
    now_iso = now_utc.strftime("%Y-%m-%dT%H:%M:%SZ")
    today = now_utc.date()

    # Load manual overrides if present
    overrides_path = DATA_DIR / "overrides.json"
    overrides: dict[str, Any] = json.loads(overrides_path.read_text(encoding="utf-8")) if overrides_path.is_file() else {}
    force_inc = set(overrides.get("force_include_ids", []))
    force_exc = set(overrides.get("force_exclude_ids", []))
    prog_overrides: dict[str, dict[str, Any]] = overrides.get("programmes", {})

    # 1. Fetch full live official EACEA catalogue
    t0 = time.perf_counter()
    all_programmes, cat_meta = fetch_full_eacea_catalogue()
    if len(all_programmes) < 50:
        raise RuntimeError(f"Safety abort: EACEA returned only {len(all_programmes)} programmes; preserving existing data.")

    # 2. First-pass candidate pool (broad recall: EU bio/med/agro/food/env/chem/AI facets + title keywords)
    candidates: list[dict[str, Any]] = []
    for p in all_programmes:
        if p["id"] in force_exc:
            continue
        cls1 = classify_biology_relevance(p)
        has_secondary = bool(set(p["eacea_fields"]) & SECONDARY_EACEA_FIELDS)
        if p["id"] in force_inc or cls1["is_relevant"] or (has_secondary and not NON_BIO_TITLE_RE.search(p["title"])):
            candidates.append(p)

    # 3. Polite parallel website enrichment on candidate pool
    enrichments: dict[str, dict[str, Any]] = {}
    if not skip_websites:
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            fut_map = {pool.submit(enrich_programme_website, p, today): p["id"] for p in candidates}
            for fut in concurrent.futures.as_completed(fut_map):
                pid = fut_map[fut]
                try:
                    enrichments[pid] = fut.result()
                except Exception:
                    enrichments[pid] = {}

    # 4. Second-pass deep classification using BOTH official EACEA metadata AND live website description!
    bio_programmes: list[dict[str, Any]] = []
    for p in candidates:
        enr = enrichments.get(p["id"], {})
        cls2 = classify_biology_relevance(p, extra_text=enr.get("extracted_text", ""))
        ov = prog_overrides.get(p["id"], {})

        if p["id"] not in force_inc and not cls2["is_relevant"]:
            continue

        funding = compute_funding_and_lifecycle(p, enr, today)
        acronym = ov.get("acronym") or p.get("acronym") or ""
        subdisciplines = ov.get("subdisciplines") or cls2["subdisciplines"] or ["Biotechnology"]
        track_type = ov.get("track_type") or cls2["track_type"]
        summary = ov.get("summary") or enr.get("summary") or (
            f"Joint European Master's programme focused on {', '.join(subdisciplines)} "
            f"({p.get('duration') or '24 months / 120 ECTS'})"
            + (f" across {', '.join(p['countries'][:4])}." if p.get("countries") else ".")
        )

        sch_dl = ov.get("scholarship_deadline", enr.get("scholarship_deadline"))
        sf_dl = ov.get("selffunded_deadline", enr.get("selffunded_deadline"))
        dl_confidence = "manual_verified" if "scholarship_deadline" in ov else ("auto_detected" if sch_dl else "verify_official")

        record = {
            "id": p["id"],
            "project_id": p["project_id"],
            "acronym": acronym,
            "title": p["title"],
            "summary": summary,
            "notes": ov.get("notes", ""),
            "subdisciplines": subdisciplines,
            "track_type": track_type,
            "eacea_fields": p["eacea_fields"],
            "countries": p["countries"],
            "universities": p["universities"],
            "duration": p["duration"] or "24 months / 120 ECTS",
            "duration_months": p["duration_months"] or 24,
            "ects": p["ects"] or 120,
            "selection_year": p["selection_year"],
            "website": p["website"],
            "apply_url": ov.get("apply_url") or enr.get("apply_url") or p["website"],
            "project_url": p["project_url"],
            "scholarship_deadline": sch_dl,
            "selffunded_deadline": sf_dl,
            "deadline_confidence": dl_confidence,
            "deadline_source_url": ov.get("deadline_source_url") or enr.get("deadline_source_url"),
            "deadline_quote": enr.get("deadline_quote"),
            "detected_dates": enr.get("detected_dates", []),
            "funding": funding,
            "classifier": {
                "score": cls2["score"],
                "matched_keywords": cls2["matched_keywords"],
            },
            "provenance": {
                "catalogue_source": CATALOGUE_URL,
                "catalogue_synced_utc": now_iso,
                "eacea_pub_date": p.get("eacea_pub_date"),
                "site_reachable": bool(enr.get("site_reachable", False)),
                "site_fingerprint": enr.get("site_fingerprint"),
            },
        }
        bio_programmes.append(record)

    # Sort deterministically: active/newest cohort + highest relevance + title
    bio_programmes.sort(key=lambda x: (-(x["selection_year"] or 0), -x["classifier"]["score"], x["title"].lower()))

    # 5. Diff against previous snapshot & update changelog cleanly
    bio_path = DATA_DIR / "biotech_programmes.json"
    changelog_path = DATA_DIR / "changelog.json"
    old_bio: list[dict[str, Any]] = []
    if bio_path.is_file():
        try:
            old_bio = json.loads(bio_path.read_text(encoding="utf-8")).get("programmes", [])
        except Exception:
            old_bio = []

    old_changelog: list[dict[str, Any]] = []
    if changelog_path.is_file():
        try:
            old_changelog = json.loads(changelog_path.read_text(encoding="utf-8")).get("events", [])
        except Exception:
            old_changelog = []

    new_events = compute_diff(old_bio, bio_programmes, now_iso) if old_bio else [
        {
            "timestamp": now_iso,
            "type": "CATALOGUE_UPDATE",
            "programme_id": "all",
            "acronym": "EACEA",
            "title": f"{len(bio_programmes)} Biology & Biotechnology Erasmus Mundus programmes verified for the 2026–2027 cycle",
            "url": CATALOGUE_URL,
            "detail": f"Includes {sum(1 for p in bio_programmes if (p.get('selection_year') or 0) >= 2026)} newly selected 2026 cohort Master's programmes across Europe.",
        }
    ]
    merged_changelog = (new_events + old_changelog)[:200]

    # Compute deterministic content hash (ignoring volatile sync timestamp) so CI commits ONLY on real changes
    stable_payload = [
        {k: v for k, v in p.items() if k != "provenance"} | {"site_fingerprint": p["provenance"]["site_fingerprint"]}
        for p in bio_programmes
    ]
    data_sha256 = hashlib.sha256(
        json.dumps(stable_payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
    ).hexdigest()

    prev_sha = ""
    stats_path = DATA_DIR / "stats.json"
    if stats_path.is_file():
        try:
            prev_sha = json.loads(stats_path.read_text(encoding="utf-8")).get("data_sha256", "")
        except Exception:
            prev_sha = ""

    # Preserve previous timestamp if underlying data is byte-identical so hourly GitHub Action produces 0 noise commits!
    effective_sync_iso = now_iso
    if prev_sha and prev_sha == data_sha256 and stats_path.is_file():
        effective_sync_iso = json.loads(stats_path.read_text(encoding="utf-8")).get("last_sync_utc", now_iso)
        for p in bio_programmes:
            p["provenance"]["catalogue_synced_utc"] = effective_sync_iso

    sub_counts: dict[str, int] = {}
    country_counts: dict[str, int] = {}
    for p in bio_programmes:
        for s in p["subdisciplines"]:
            sub_counts[s] = sub_counts.get(s, 0) + 1
        for c in p["countries"]:
            country_counts[c] = country_counts.get(c, 0) + 1

    elapsed_s = round(time.perf_counter() - t0, 2)
    stats = {
        "tool": "Erasmus with Hasan",
        "version": "1.0.0",
        "last_sync_utc": effective_sync_iso,
        "eacea_last_updated": cat_meta.get("eacea_last_updated"),
        "catalogue_total": len(all_programmes),
        "bio_total": len(bio_programmes),
        "new_cohort_2026": sum(1 for p in bio_programmes if (p.get("selection_year") or 0) >= 2026),
        "sites_reachable": sum(1 for p in bio_programmes if p["provenance"]["site_reachable"]),
        "deadlines_detected": sum(1 for p in bio_programmes if p.get("scholarship_deadline")),
        "data_sha256": data_sha256,
        "subdiscipline_counts": dict(sorted(sub_counts.items(), key=lambda kv: (-kv[1], kv[0]))),
        "top_countries": dict(sorted(country_counts.items(), key=lambda kv: (-kv[1], kv[0]))[:15]),
        "changes_in_last_run": len(new_events),
        "sync_duration_s": elapsed_s,
    }

    # Write outputs only if first run or actual data changed (keeps git history 100% clean)
    if data_sha256 != prev_sha or not bio_path.is_file():
        (DATA_DIR / "all_catalogue.json").write_text(
            json.dumps(
                {"source": CATALOGUE_URL, "synced_utc": effective_sync_iso, "total": len(all_programmes), "programmes": all_programmes},
                indent=2,
                ensure_ascii=False,
            ) + "\n",
            encoding="utf-8",
        )
        bio_path.write_text(
            json.dumps(
                {"source": CATALOGUE_URL, "synced_utc": effective_sync_iso, "data_sha256": data_sha256, "total": len(bio_programmes), "programmes": bio_programmes},
                indent=2,
                ensure_ascii=False,
            ) + "\n",
            encoding="utf-8",
        )
        changelog_path.write_text(
            json.dumps({"updated_utc": effective_sync_iso, "events": merged_changelog}, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        stats_path.write_text(json.dumps(stats, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        bootstrap_payload = {
            "bio": {"source": CATALOGUE_URL, "synced_utc": effective_sync_iso, "data_sha256": data_sha256, "total": len(bio_programmes), "programmes": bio_programmes},
            "stats": stats,
            "changelog": {"updated_utc": effective_sync_iso, "events": merged_changelog},
        }
        (DATA_DIR / "bootstrap.js").write_text(
            "window.HASAN_ERASMUS_BOOTSTRAP = " + json.dumps(bootstrap_payload, ensure_ascii=False) + ";\n",
            encoding="utf-8",
        )
        write_rss_feed(bio_programmes, merged_changelog, now_utc)
        write_ics_calendar(bio_programmes, now_utc)
        write_llms_txt(stats, bio_programmes)
        # Write clean SEO sitemap.xml & robots.txt
        today_ymd = now_utc.strftime("%Y-%m-%d")
        sitemap_xml = (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
            f"  <url><loc>{SITE_URL}</loc><lastmod>{today_ymd}</lastmod><changefreq>daily</changefreq><priority>1.0</priority></url>\n"
            f"  <url><loc>{SITE_URL}feed.xml</loc><lastmod>{today_ymd}</lastmod><changefreq>daily</changefreq><priority>0.8</priority></url>\n"
            f"  <url><loc>{SITE_URL}deadlines.ics</loc><lastmod>{today_ymd}</lastmod><changefreq>daily</changefreq><priority>0.7</priority></url>\n"
            "</urlset>\n"
        )
        (ROOT / "sitemap.xml").write_text(sitemap_xml, encoding="utf-8")
        (ROOT / "robots.txt").write_text(f"User-agent: *\nAllow: /\nSitemap: {SITE_URL}sitemap.xml\n", encoding="utf-8")
        changed = True
    else:
        changed = False

    print("==========================================================================")
    print("  ERASMUS WITH HASAN — LIVE OFFICIAL EACEA SYNC COMPLETE")
    print("==========================================================================")
    print(f"Official EACEA catalogue scanned : {stats['catalogue_total']} active programmes")
    print(f"Biology & Biotech tracked        : {stats['bio_total']} programmes ({stats['new_cohort_2026']} from 2026 cohort)")
    print(f"Official sites reachable         : {stats['sites_reachable']}/{stats['bio_total']}")
    print(f"Live deadline signals detected   : {stats['deadlines_detected']}/{stats['bio_total']}")
    print(f"Subdisciplines                   : {stats['subdiscipline_counts']}")
    print(f"Data SHA-256                     : {data_sha256[:16]}... | Changed: {changed} | Elapsed: {elapsed_s}s")
    print("==========================================================================")
    return stats


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Sync live official EACEA Erasmus Mundus Biology & Biotech data.")
    parser.add_argument("--skip-websites", action="store_true", help="Skip external consortium website enrichment")
    args = parser.parse_args(argv)
    run_sync(skip_websites=args.skip_websites)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
