"""ECB decision parser. Fail closed on ambiguous releases."""
import datetime as dt
import re
from urllib.parse import urljoin, urlsplit
from bs4 import BeautifulSoup
from net import get

INDEX = "https://www.ecb.europa.eu/press/press_conference/html/index.en.html"

def parse(html, url, today):
    m = re.search(r"/ecb\.mp(\d{6})~[a-f0-9]+\.en\.html$", urlsplit(url).path)
    if not m or urlsplit(url).netloc != "www.ecb.europa.eu":
        raise ValueError("ECB release URL invalid")
    announced = dt.datetime.strptime(m[1], "%y%m%d").date()
    if announced > today:
        raise ValueError("Future release")
    text = re.sub(r"\s+", " ", BeautifulSoup(html, "html.parser").get_text(" ", strip=True))
    action = re.search(r"Governing Council (?:today )?decided to (raise|lower|cut|reduce|increase) the three key ECB interest rates by (\d+) basis points", text, re.I)
    rates = re.search(r"interest rates on the deposit facility, the main refinancing operations and the marginal lending facility will be (?:increased|reduced|lowered|raised) to (-?\d+(?:\.\d+)?)\s*%,\s*(-?\d+(?:\.\d+)?)\s*% and (-?\d+(?:\.\d+)?)\s*% respectively,? with effect from (\d{1,2} [A-Za-z]+ \d{4})", text, re.I)
    if action and rates:
        bp = int(action[2]) * (1 if action[1].lower() in ("raise","increase") else -1)
        effective = dt.datetime.strptime(rates[4], "%d %B %Y").date()
    else:
        hold = re.search(r"Governing Council (?:today )?decided to keep the three key ECB interest rates unchanged", text, re.I)
        rates = re.search(r"interest rates on the deposit facility, the main refinancing operations and the marginal lending facility will remain unchanged at (-?\d+(?:\.\d+)?)\s*%,\s*(-?\d+(?:\.\d+)?)\s*% and (-?\d+(?:\.\d+)?)\s*% respectively", text, re.I)
        if not hold or not rates:
            raise ValueError("ECB decision not recognized")
        bp, effective = 0, announced
    values = [float(rates[i]) for i in (1,2,3)]
    if not (-5 <= values[0] <= values[1] <= values[2] <= 30 and abs(bp) <= 300 and announced <= effective <= announced + dt.timedelta(days=31)):
        raise ValueError("ECB inconsistent decision")
    return dict(announcement_date=announced.isoformat(), effective_date=effective.isoformat(), value=values[0], bp=bp, type="hausse" if bp>0 else "baisse" if bp<0 else "maintien", source="BCE — communiqué officiel", url=url, series="ECB monetary policy decision DFR")

def fetch_latest(today):
    soup = BeautifulSoup(get(INDEX).text, "html.parser")
    links = set()
    for a in soup.select("a[href]"):
        url = urljoin(INDEX,a["href"])
        m = re.search(r"/ecb\.mp(\d{6})~[a-f0-9]+\.en\.html$", urlsplit(url).path)
        if m and urlsplit(url).netloc == "www.ecb.europa.eu" and dt.datetime.strptime(m[1], "%y%m%d").date() <= today:
            links.add(url)
    if not links:
        raise ValueError("No ECB release")
    url = max(links,key=lambda u: re.search(r"ecb\.mp(\d{6})",u)[1])
    return parse(get(url).text,url,today)
