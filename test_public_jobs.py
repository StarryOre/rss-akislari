import unittest
from datetime import datetime
from unittest.mock import patch
from xml.etree import ElementTree as ET
from job_common import ZONE, NOW
from public_jobs import alternative, extract, parse_end, reviewed, extra_jobs


class PublicTests(unittest.TestCase):
    def test_time(self):
        self.assertEqual(len(reviewed(datetime(2026, 12, 26, tzinfo=ZONE))), 1)
        self.assertFalse(reviewed(datetime(2027, 1, 7, 13, 1, tzinfo=ZONE)))
        self.assertEqual(parse_end('Başvuru bitiş tarihi: 07.01.2027 13:00').hour, 13)

    def test_alt(self):
        self.assertTrue(alternative("KPSS'siz büro personeli"))
        self.assertTrue(alternative('Büro işçisi', local=True))
        self.assertFalse(alternative('Büro personeli KPSS P3 75', local=True))
        self.assertFalse(alternative('KPSS’siz büro personeli vardiyalı'))
        self.assertFalse(alternative('KPSS’siz insan kaynakları müdürü alacak'))
        self.assertFalse(alternative('Temizlik görevlisi', local=True))
        self.assertFalse(alternative('KPSS’siz büro personeli B sınıfı ehliyet'))

    def test_expired(self):
        i = ET.fromstring('<item><link>https://www.iskur.gov.tr/medya/a.pdf</link>'
                          '<pubDate>Thu, 01 Jan 2004 09:00:00 +0300</pubDate><category>İŞKUR Bursa</category>'
                          '<description>Son tarih · 02.01.2004 17:00</description></item>')
        with patch('public_jobs.get') as get:
            self.assertIsNone(extract(i))
            get.assert_not_called()

    def test_secondary(self):
        pages = ['<a href="/ilan/1/">Kurum KPSS’siz büro personeli alacak</a>',
                 '<main>İlan Özeti Son Başvuru 01.05.2099 KPSS şartı yok'
                 '<a href="https://www.iskur.gov.tr/medya/abc.pdf">Metin</a></main>']
        with patch('public_jobs.get', side_effect=[p.encode() for p in pages]):
            self.assertEqual(extra_jobs()[0].url, 'https://www.iskur.gov.tr/medya/abc.pdf')
