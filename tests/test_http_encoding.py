"""Regression: HTML UTF-8 metadata must override requests' guessed Latin-1."""
import os
import sys
import unittest
from types import SimpleNamespace

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'robot'))
from net import Resp


class TestHTTPEncoding(unittest.TestCase):
    def response(self, content, content_type='text/html', encoding='ISO-8859-1'):
        raw = SimpleNamespace(status_code=200, headers={'Content-Type': content_type},
                              url='https://www.federalreserve.gov/', encoding=encoding)
        return Resp(raw, content)

    def test_fed_narrow_space(self):
        text = '<meta charset="utf-8"><p>1/4\u202fpercentage point</p>'
        self.assertEqual(self.response(text.encode()).text, text)

    def test_html_http_equiv(self):
        text = '<meta http-equiv="Content-Type" content="text/html; charset=utf-8">é'
        self.assertEqual(self.response(text.encode()).text, text)

    def test_explicit_header_kept(self):
        text = '<p>café</p>'
        self.assertEqual(self.response(text.encode('latin1'), 'text/html; charset=ISO-8859-1').text, text)

    def test_utf8_bom(self):
        self.assertEqual(self.response(b'\xef\xbb\xbf' + '1/4\u202fpoint'.encode()).text, '1/4\u202fpoint')

    def test_csv_unchanged(self):
        self.assertEqual(self.response(b'date,value\n2026-01-01,2.0', 'text/csv').text, 'date,value\n2026-01-01,2.0')

    def test_invalid_codec_falls_back(self):
        text = '<meta charset="unknown-codec">é'
        self.assertEqual(self.response(text.encode()).text, text)


if __name__ == '__main__':
    unittest.main()
