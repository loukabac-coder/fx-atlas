import datetime as dt
import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"robot"))
import ecb
import update
import fed

class ECBTest(unittest.TestCase):
    def test_announcement(self):
        html = "The Governing Council today decided to raise the three key ECB interest rates by 25 basis points. The interest rates on the deposit facility, the main refinancing operations and the marginal lending facility will be increased to 2.75%, 2.90% and 3.15% respectively, with effect from 23 December 2026."
        d = ecb.parse(html,"https://www.ecb.europa.eu/press/pr/date/2026/html/ecb.mp261217~abcdef.en.html",dt.date(2026,12,22))
        self.assertEqual(d["value"],2.75)
        self.assertEqual(d["effective_date"],"2026-12-23")
        m={}
        fed.update_meetings(m,dict(d,range=None),dt.date(2026,12,22))
        self.assertEqual(m["last"]["decision"]["type"],"hausse")
        self.assertNotIn("last_change",m)
    def test_no_inferred_hold(self):
        self.assertEqual(update.decision_at([("2026-12-16",2.5),("2026-12-22",2.5)],"2026-12-17")["type"],"inconnue")
    def test_reject_ambiguous(self):
        with self.assertRaises(ValueError):
            ecb.parse("No decision","https://www.ecb.europa.eu/press/pr/date/2026/html/ecb.mp261217~abcdef.en.html",dt.date(2026,12,22))
