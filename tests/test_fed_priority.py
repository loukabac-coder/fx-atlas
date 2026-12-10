"""Synthetic regression fixtures: values here are test inputs, never site data."""
import contextlib
import copy
import datetime as dt
import io
import os
import sys
import unittest
from unittest.mock import patch
from types import SimpleNamespace

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'robot'))
import fed as F
import update as U

DAY = dt.date(2026, 12, 10)
URL = 'https://www.federalreserve.gov/newsevents/pressreleases/monetary20261209a.htm'
NOTE_URL = URL.replace('a.htm', 'a1.htm')
STATEMENT = ('<p>December 09, 2026</p><p>The Committee decided to raise the target range '
             'for the federal funds rate by 1/4 percentage point to 4 to 4-1/4 percent.</p>'
             f'<a href="{NOTE_URL}">Implementation Note issued December 9, 2026</a>')
NOTE = ('<p>Effective December 10, 2026, the Federal Open Market Committee directs the Desk to:</p>'
        '<li>Undertake operations to maintain the federal funds rate in a target range of 4 to 4-1/4 percent.</li>'
        '<li>Interest on reserve balances: 4.15 percent.</li>')


def event():
    return dict(F.parse_decision(STATEMENT, URL, NOTE, NOTE_URL, DAY),
                live=True, checked_at='2026-12-10T12:00:00+00:00')


def state():
    return {'good': {}, 'pending': {}, 'history': {}, 'governors': {}, 'calendars': {}}


class TestFedParser(unittest.TestCase):
    def test_fraction_variants(self):
        for value in ('4-1/4', '4 1/4', '4¼', '4.25', '4‑1/4'):
            with self.subTest(value=value):
                self.assertEqual(F.number(value), 4.25)

    def test_dates_range_and_basis_points(self):
        e = event()
        self.assertEqual(e['range'], [4, 4.25])
        self.assertEqual(e['value'], 4.125)
        self.assertEqual(e['bp'], 25)
        self.assertEqual(e['announcement_date'], '2026-12-09')
        self.assertEqual(e['effective_date'], '2026-12-10')

    def test_maintain(self):
        html = STATEMENT.replace('raise', 'maintain').replace('by 1/4 percentage point to', 'at')
        self.assertEqual(F.parse_decision(html, URL, NOTE, NOTE_URL, DAY)['bp'], 0)

    def test_lower(self):
        self.assertEqual(F.parse_decision(STATEMENT.replace('raise', 'lower'), URL, NOTE, NOTE_URL, DAY)['bp'], -25)

    def test_contradictory_note_rejected(self):
        with self.assertRaises(ValueError):
            F.parse_decision(STATEMENT, URL, NOTE.replace('4-1/4', '4-1/2'), NOTE_URL, DAY)

    def test_missing_directive_rejected(self):
        with self.assertRaises(ValueError):
            F.parse_decision(STATEMENT, URL, '<p>IORB 4.15 percent</p>', NOTE_URL, DAY)

    def test_foreign_domain_rejected(self):
        with self.assertRaises(ValueError):
            F.parse_decision(STATEMENT, URL.replace('www.federalreserve.gov', 'example.com'), NOTE, NOTE_URL, DAY)

    def test_future_announcement_rejected(self):
        with self.assertRaises(ValueError):
            F.parse_decision(STATEMENT, URL, NOTE, NOTE_URL, dt.date(2026, 12, 8))

    def test_mismatched_note_date_rejected(self):
        with self.assertRaises(ValueError):
            F.parse_decision(STATEMENT, URL, NOTE, NOTE_URL.replace('1209', '1028'), DAY)

    def test_discovery_ignores_future_links(self):
        calendar = f'<a href="{URL}">HTML</a><a href="{URL.replace("20261209", "20270127")}">Future</a>'
        pages = {F.CALENDAR: calendar, URL: STATEMENT, NOTE_URL: NOTE}
        with patch.object(F, 'get', side_effect=lambda u: SimpleNamespace(text=pages[u])):
            self.assertEqual(F.fetch_latest(DAY)['range'], [4, 4.25])

    def test_no_guessed_note_url(self):
        pages = {F.CALENDAR: f'<a href="{URL}">HTML</a>', URL: STATEMENT.split('<a')[0]}
        with patch.object(F, 'get', side_effect=lambda u: SimpleNamespace(text=pages[u])):
            with self.assertRaises(ValueError):
                F.fetch_latest(DAY)

    def test_official_decision_beats_lagging_nyfed(self):
        self.assertEqual(F.candidate(event(), (3.75, 4, '2026-12-08'), DAY)['value'], 4.125)

    def test_future_effect_not_applied_early(self):
        rec = F.candidate(event(), (3.75, 4, '2026-12-08'), dt.date(2026, 12, 9))
        self.assertEqual(rec['value'], 3.875)

    def test_nyfed_fallback_without_statement(self):
        self.assertEqual(F.candidate(None, (4, 4.25, '2026-12-10'), DAY)['value'], 4.125)

    def test_cached_decision_does_not_block_newer_nyfed(self):
        e = dict(event(), live=False)
        self.assertEqual(F.candidate(e, (4.25, 4.5, '2026-12-11'), DAY + dt.timedelta(days=1))['value'], 4.375)

    def test_future_nyfed_ignored(self):
        self.assertIsNone(F.candidate(None, (4, 4.25, '2026-12-11'), DAY))

    def test_official_decision_on_announcement_day(self):
        meetings = {'last': {'date': '2026-10-28'}, 'next': {'date': '2026-12-09'},
                    'upcoming': ['2026-12-09', '2027-01-27']}
        F.update_meetings(meetings, event(), dt.date(2026, 12, 9))
        self.assertEqual(meetings['last']['decision']['bp'], 25)
        self.assertEqual(meetings['next']['date'], '2027-01-27')
        self.assertNotIn('last_change', meetings)

    def test_old_statement_does_not_replace_later_meeting(self):
        meetings = {'last': {'date': '2027-01-27', 'decision': {'type': 'inconnue'}}}
        F.update_meetings(meetings, event(), dt.date(2027, 1, 28))
        self.assertEqual(meetings['last']['date'], '2027-01-27')


class TestFedIntegration(unittest.TestCase):
    def setUp(self):
        self.today = patch.object(U, 'TODAY', DAY)
        self.today.start()
        self.addCleanup(self.today.stop)
        self.output = contextlib.redirect_stdout(io.StringIO())
        self.output.__enter__()
        self.addCleanup(self.output.__exit__, None, None, None)
        U.LOG.clear()

    def build(self, e=None, st=None, code='US', ny=(3.75, 4, '2026-12-08')):
        config = {'code': code, 'name': code, 'geo': ['USA'], 'cb': 'Test', 'currency': 'USD'}
        last = {'date': '2026-12-09', 'decision': {'type': 'inconnue'}}
        meetings = {'status': 'ok', 'last': last, 'upcoming': ['2027-01-27'], 'next': {'date': '2027-01-27'}}
        with patch.object(U, 'build_meetings', return_value=copy.deepcopy(meetings)):
            return U.build_country(config, st or state(), {code: [('2026-11-30', 3.875)]}, None,
                                   {}, ny if code == 'US' else None,
                                   {code: [('2026-10', 3.0)]}, None, {}, {}, e)

    def test_bis_lag_no_longer_blocks_fed(self):
        c, h = self.build(event())
        self.assertEqual(c['metrics']['policy']['value'], 4.125)
        self.assertEqual(c['metrics']['policy']['range'], [4, 4.25])
        self.assertEqual(c['metrics']['policy']['status'], 'ok')
        self.assertEqual(c['metrics']['real']['value'], 1.125)
        self.assertEqual(c['meetings']['last']['decision']['type'], 'hausse')
        self.assertEqual(h['policy'][-1], ['2026-12-10', 4.125])

    def test_no_source_keeps_previous_range_and_date(self):
        st = state()
        previous = F.candidate(event(), None, DAY)
        st['good']['US:policy'] = previous
        st['history']['US'] = {'policy': [['2026-12-10', 4.125]]}
        c, h = self.build(None, st, ny=None)
        self.assertEqual(c['metrics']['policy']['value'], 4.125)
        self.assertEqual(c['metrics']['policy']['date'], '2026-12-10')
        self.assertEqual(c['metrics']['policy']['range'], [4, 4.25])
        self.assertEqual(c['metrics']['policy']['status'], 'pas_a_jour')
        self.assertEqual(h['policy'][-1][1], 4.125)

    def test_other_country_warns_immediately_after_meeting(self):
        c, _ = self.build(code='CA')
        self.assertEqual(c['metrics']['policy']['status'], 'ancien')
        self.assertEqual(c['metrics']['real']['status'], 'ancien')

    def test_future_metric_rejected(self):
        st = state()
        rec = U.accept_metric('policy', 'US', {'value': 4.125, 'date': '2026-12-11', 'source': 'test'}, st)
        self.assertIsNone(rec['value'])

    def test_no_false_hold_on_meeting_day(self):
        s = [('2026-12-08', 3.875), ('2026-12-09', 3.875)]
        self.assertEqual(U.decision_at(s, '2026-12-09')['type'], 'inconnue')

    def test_quality_counts_old_and_absent_countries(self):
        countries = {'US': {'metrics': {'policy': {'value': 3.875, 'status': 'ancien'},
                                       'cpi': {'value': 3, 'status': 'ok'}}}}
        self.assertEqual(F.missing_essentials(['US', 'CA'], countries), ['US:policy', 'CA:policy', 'CA:cpi'])

    def test_derived_target_warning(self):
        rec = U.derived(1.0, [{'date': '2026-10', 'status': 'ok'}, {'status': 'a_verifier'}], 'test')
        self.assertEqual(rec['status'], 'ancien')


if __name__ == '__main__':
    unittest.main()
