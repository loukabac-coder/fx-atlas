"""Live integration check. Run explicitly, not during offline unittest discovery."""
import datetime as dt
import json
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'robot'))
import fed
from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = ROOT / 'fed-evidence'
EVIDENCE.mkdir(exist_ok=True)
original_get = fed.get
count = 0


def recorded_get(url, *args, **kwargs):
    global count
    response = original_get(url, *args, **kwargs)
    count += 1
    stem = f'{count:02d}-' + re.sub(r'[^A-Za-z0-9._-]+', '_', url.split('/')[-1])
    (EVIDENCE / (stem + '.html')).write_bytes(response.content)
    text = fed.clean(BeautifulSoup(response.text, 'html.parser').get_text(' ', strip=True))
    (EVIDENCE / (stem + '.txt')).write_text(text, encoding='utf-8')
    print('FED_SOURCE', url, 'encoding=', response.encoding, flush=True)
    if 'fomccalendars' not in url:
        for match in re.finditer(r'federal funds|Effective|Committee decided', text, re.I):
            print('FED_EXCERPT', repr(text[max(0, match.start()-150):match.end()+350]), flush=True)
    return response


fed.get = recorded_get
result = fed.fetch_latest(dt.datetime.now(dt.timezone.utc).date())
(EVIDENCE / 'parsed.json').write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding='utf-8')
print('FED_PARSED', json.dumps(result, ensure_ascii=False), flush=True)
