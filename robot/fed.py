"""FOMC decisions read from the Federal Reserve, not inferred from BIS lag.

Only published, linked official HTML is used. Announcement and effective dates
are distinct; parsing disagreements fail closed and never supply a guessed rate.
"""
import datetime as dt
import hashlib
import math
import re
from fractions import Fraction
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup
from net import get

CALENDAR = "https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm"
NYFED = "https://markets.newyorkfed.org/api/rates/unsecured/effr/last/1.json"
NUMBER = r"(?:\d+\s*[- ]\s*\d+/\d+|\d+/\d+|\d+(?:\.\d+)?)"
PAIR = rf"(?P<lo>{NUMBER})\s+(?:to|and)\s+(?P<hi>{NUMBER})\s*(?:percent|%)"
MONTH = r"(?:January|February|March|April|May|June|July|August|September|October|November|December)"
DATE = rf"{MONTH}\s+\d{{1,2}},\s+\d{{4}}"


def clean(text):
    for glyph, fraction in {"¼": " 1/4", "½": " 1/2", "¾": " 3/4"}.items():
        text = text.replace(glyph, fraction)
    text = text.replace("–", "-").replace("−", "-").replace("‑", "-")
    return re.sub(r"\s+", " ", text).strip()


def number(text):
    text = clean(text)
    mixed = re.fullmatch(r"(\d+)[ -]+(\d+/\d+)", text)
    value = Fraction(mixed[1]) + Fraction(mixed[2]) if mixed else Fraction(text)
    return float(value)


def official_url(url, base=CALENDAR):
    url = urljoin(base, url)
    p = urlsplit(url)
    if p.scheme != "https" or p.netloc != "www.federalreserve.gov":
        raise ValueError("Fed: URL hors du domaine officiel")
    return url


def release_date(url):
    match = re.search(r"/monetary(\d{8})[a-z](?:1)?\.htm$", urlsplit(url).path)
    if not match:
        raise ValueError("Fed: identifiant de communiqué non reconnu")
    return dt.datetime.strptime(match[1], "%Y%m%d").date()


def read_range(match):
    lo, hi = number(match["lo"]), number(match["hi"])
    if not (math.isfinite(lo) and math.isfinite(hi) and 0 <= lo < hi <= 30 and hi - lo <= 2):
        raise ValueError("Fed: fourchette incohérente")
    return [lo, hi]


def parse_decision(statement_html, statement_url, note_html, note_url, today):
    """Parse a matched statement and implementation note, with cross-checks."""
    statement_url, note_url = official_url(statement_url), official_url(note_url)
    announced = release_date(statement_url)
    if announced > today or release_date(note_url) != announced:
        raise ValueError("Fed: dates de publication incohérentes ou futures")
    text = clean(BeautifulSoup(statement_html, "html.parser").get_text(" ", strip=True))
    note = clean(BeautifulSoup(note_html, "html.parser").get_text(" ", strip=True))
    # Match the committee decision, not a dissent, IORB or the discount rate.
    pattern = (rf"(?:Committee|FOMC)\s+(?:decided|voted)\s+to\s+"
               rf"(?P<action>raise|increase|lower|reduce|maintain|keep|leave)\s+"
               rf"the target range for the federal funds rate\s+"
               rf"(?:by\s+(?P<amount>{NUMBER})\s+percentage points?\s+)?"
               rf"(?:to|at)\s+{PAIR}")
    m = re.search(pattern, text, re.I)
    if not m:
        raise ValueError("Fed: décision du comité non reconnue dans le communiqué")
    bounds = read_range(m)
    action = m["action"].lower()
    if action in ("maintain", "keep", "leave"):
        bp, kind = 0, "maintien"
    else:
        if m["amount"] is None:
            raise ValueError("Fed: ampleur de la décision absente")
        sign = 1 if action in ("raise", "increase") else -1
        raw_bp = number(m["amount"]) * 100
        if raw_bp <= 0 or raw_bp > 300 or abs(raw_bp - round(raw_bp)) > 1e-8:
            raise ValueError("Fed: variation non plausible")
        bp, kind = sign * round(raw_bp), "hausse" if sign > 0 else "baisse"
    effective = re.search(rf"Effective\s+({DATE}),?\s+the Federal Open Market Committee directs the Desk", note, re.I)
    directive = re.search(rf"federal funds rate in a target range of\s+{PAIR}", note, re.I)
    if not effective or not directive:
        raise ValueError("Fed: date d'entrée en vigueur ou directive absente")
    effective_date = dt.datetime.strptime(effective[1], "%B %d, %Y").date()
    if not (announced <= effective_date <= announced + dt.timedelta(days=31)):
        raise ValueError("Fed: date d'entrée en vigueur incohérente")
    if read_range(directive) != bounds:
        raise ValueError("Fed: communiqué et note d'application se contredisent")
    return {"announcement_date": announced.isoformat(), "effective_date": effective_date.isoformat(),
            "range": bounds, "value": sum(bounds) / 2, "type": kind, "bp": bp,
            "source": "Réserve fédérale — communiqué FOMC et note d'application",
            "url": statement_url, "implementation_url": note_url,
            "series": "FOMC target range (official statement + implementation note)",
            "statement_sha256": hashlib.sha256(statement_html.encode()).hexdigest(),
            "implementation_sha256": hashlib.sha256(note_html.encode()).hexdigest()}


def fetch_latest(today):
    """Discover the newest published statement from the official calendar."""
    calendar_html = get(CALENDAR).text
    soup = BeautifulSoup(calendar_html, "html.parser")
    links = set()
    for a in soup.select("a[href]"):
        try:
            url = official_url(a["href"])
        except ValueError:
            continue
        if re.search(r"/monetary\d{8}[a-z]\.htm$", urlsplit(url).path) and release_date(url) <= today:
            links.add(url)
    if not links:
        raise ValueError("Fed: aucun communiqué lié sur le calendrier officiel")
    url = max(links, key=lambda u: (release_date(u), u))
    statement = get(url).text
    note_links = []
    for a in BeautifulSoup(statement, "html.parser").select("a[href]"):
        if "implementation note" not in a.get_text(" ", strip=True).lower():
            continue
        candidate = official_url(a["href"], url)
        if release_date(candidate) == release_date(url):
            note_links.append(candidate)
    if len(set(note_links)) != 1:
        raise ValueError("Fed: lien de note d'application absent ou ambigu")
    note_url = note_links[0]
    result = parse_decision(statement, url, get(note_url).text, note_url, today)
    result["checked_at"] = dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()
    return result


def candidate(decision, ny_range, today):
    """Prefer the actual decision. NYFed is fallback or a dated confirmation."""
    valid_ny = None
    if ny_range:
        lo, hi, date = ny_range
        day = dt.date.fromisoformat(date)
        if day <= today and all(math.isfinite(x) for x in (lo, hi)) and 0 <= lo < hi <= 30:
            valid_ny = {"value": (lo + hi) / 2, "date": date, "range": [lo, hi],
                        "source": "Fed de New York — fourchette cible", "url": NYFED,
                        "series": "EFFR API targetRateFrom/targetRateTo (not EFFR rate)"}
    active = decision and decision["effective_date"] <= today.isoformat()
    if active and not decision.get("live", True) and valid_ny and valid_ny["date"] > decision["effective_date"] and valid_ny["range"] != decision["range"]:
        return valid_ny  # The cached announcement must not block a newer official observation.
    if active:
        rec = {k: decision[k] for k in ("value", "range", "source", "series", "url",
               "announcement_date", "effective_date", "implementation_url", "checked_at") if k in decision}
        rec["date"] = decision["effective_date"]
        rec["verified_through"] = decision["announcement_date"]
        if valid_ny and valid_ny["date"] >= rec["date"] and valid_ny["range"] == rec["range"]:
            rec["confirmation_date"] = valid_ny["date"]
            rec["confirmation_url"] = NYFED
            rec["verified_through"] = max(rec["verified_through"], valid_ny["date"])
        rec["rate_note"] = (f"Fourchette cible {rec['range'][0]:.2f}–{rec['range'][1]:.2f} %. "
                            f"Annoncée le {decision['announcement_date']}, en vigueur le {decision['effective_date']}. "
                            "Valeur comparée = milieu de fourchette, pas borne haute ni EFFR.")
        return rec
    return valid_ny


def update_meetings(meetings, decision, today):
    """The official decision also works on announcement day, before effect."""
    if not decision or decision["announcement_date"] > today.isoformat():
        return
    announced = decision["announcement_date"]
    last = (meetings.get("last") or {}).get("date")
    if last and last > announced:
        return
    meetings["last"] = {"date": announced, "decision": {
        "type": decision["type"], "bp": decision["bp"], "new": decision["value"],
        "range": decision["range"], "effective_date": decision["effective_date"],
        "source": decision["source"], "url": decision["url"], "method": "official_statement"}}
    meetings["upcoming"] = [d for d in meetings.get("upcoming", []) if d > announced]
    if (meetings.get("next") or {}).get("date") == announced:
        meetings["next"] = {"date": next(iter(meetings["upcoming"]), None)}
    if decision["bp"] and decision["effective_date"] <= today.isoformat():
        meetings["last_change"] = {"date": decision["effective_date"], "bp": decision["bp"],
                                   "new": decision["value"], "url": decision["url"]}


def missing_essentials(codes, countries):
    """Include old data AND absent countries; never report false 0% missing."""
    return [f"{code}:{kind}" for code in codes for kind in ("policy", "cpi")
            if countries.get(code, {}).get("robot_error") or
            countries.get(code, {}).get("metrics", {}).get(kind, {}).get("value") is None or
            countries.get(code, {}).get("metrics", {}).get(kind, {}).get("status") != "ok"]
