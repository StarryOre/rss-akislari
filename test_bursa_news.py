"""Offline coverage for local news selection and per-source failures."""
import os
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from email.utils import format_datetime
from lxml import etree as E

import bursa
from bursa_filter import select


def article(title, slug):
    url = 'https://example.org/' + slug
    item = E.Element('item')
    for key, value in [('title', title), ('link', url), ('guid', url),
                       ('pubDate', format_datetime(bursa.now))]:
        E.SubElement(item, key).text = value
    return {url: item}


class Selection(unittest.TestCase):
    def test_previous_guid(self):
        old = article("BUDO yolcuları dikkat! 8 ocak'ta yeni dönem başlıyor", 'old')
        new = article("Bursa’da BUDO yolcuları dikkat! 8 Ocak’tan itibaren değişiyor", 'new')
        self.assertEqual(select(old, new), old)

    def test_planning_update(self):
        a = article("Bursa’da 8 bölgede imar planı değişti! İşte düzenleme yapılan mahalleler...", 'a')
        b = article("Bursa'da 8 bölgede imar planı değişti! 18 Ocak'a kadar ...", 'b')
        self.assertEqual(select(a, b), a)

    def test_keep_different(self):
        for a, b in [
            ('Nilüfer su kesintisi 3 saat sürecek', 'Gemlik su kesintisi 3 saat sürecek'),
            ('Bursa Çalı Mahallesi su kesintisi 3 saat sürecek', 'Bursa Ataevler Mahallesi su kesintisi 3 saat sürecek'),
            ('Bursa 21 Aralık elektrik kesintisi', 'Bursa 22 Aralık elektrik kesintisi'),
            ('Bursa 2 saat su kesintisi', 'Bursa 5 saat su kesintisi'),
            ('BURULAŞ 35/E2 otobüs hattının güzergahı değişti', 'BURULAŞ 35/E3 otobüs hattının güzergahı değişti'),
            ('BUDO seferleri iptal edildi', 'BUDO seferleri yeniden başladı'),
        ]:
            with self.subTest(title=a):
                self.assertEqual(len(select(article(a,'1'), article(b,'2'))), 2)

    def test_topics(self):
        for title in ['Bursa Çalı Yolu genişletme çalışmaları durdu',
                      'Bursa’da turuncu kodlu fırtına uyarısı',
                      'Bursa Büyükşehir Meclisi 13 karar aldı',
                      'Bursa’da 8 bölgede imar planı değişti',
                      'BUSKİ 9 saatlik su kesintisi duyurdu',
                      'Bursa’da kaza nedeniyle yol trafiğe kapatıldı',
                      'Bursa’da okullar tatil edildi',
                      'Bursa Teleferik seferleri durduruldu']:
            self.assertTrue(select({}, article(title,'a')), title)
        for title in ['Bursa’da yine kaza', 'Bursa’da bugün hava nasıl olacak?',
                      'Bursaspor kadrosu belli oldu', 'Bursa’da otobüs otomobile çarptı',
                      'Bursa’da kaçak sigara operasyonu', 'Belediye başkanından ziyaret',
                      'Bursa kredi kartı kullananlara kritik uyarı', 'Bursa’da nöbetçi eczaneler', 'Bursa’da okullar tatil mi?']:
            self.assertFalse(select({}, article(title,'b')), title)

    def test_no_quota(self):
        data = {}
        for k in range(1, 41):
            data.update(article(f'Bursa {k} saat su kesintisi', str(k)))
        self.assertEqual(len(select({}, data)), 40)


class Health(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(tmp.name)
        self.out = self.enterContext(redirect_stdout(StringIO()))
        self.path = Path('bursa-haber.xml')
        self.results = {(d,'haber'): 'ok' for d in bursa.sites}
        self.first = next(iter(self.results))
        for domain, _ in self.results:
            file = Path(domain.split('.')[0]+'-haber.xml')
            bursa.save(file, domain, 'https://example.org', article('Bursa su kesintisi',domain), 100)

    def publish(self):
        return bursa.publish('haber', 'Yerel Haberler', self.results, set())

    def test_repeat_and_recovery(self):
        self.results[self.first] = 'offline'
        self.assertFalse(self.publish())
        self.assertIn('::warning::', self.out.getvalue())
        self.assertFalse(self.publish())
        self.assertTrue(self.publish())
        self.assertEqual(bursa.old_failures(self.path), {self.first[0]: 3})
        self.results[self.first] = 'ok'
        self.assertFalse(self.publish())
        self.assertEqual(bursa.old_failures(self.path), {})
        self.assertEqual(len(bursa.read(self.path)), 1)

    def test_outage_preserves_file(self):
        self.publish()
        before = self.path.read_bytes()
        self.results = dict.fromkeys(self.results, 'offline')
        self.assertTrue(self.publish())
        self.assertEqual(before, self.path.read_bytes())

    def test_unexpected_error(self):
        self.results[self.first] = 'error'
        self.assertTrue(self.publish())

    def test_author_index_optional(self):
        root = E.fromstring(b'<rss><channel><item><title>Test</title><link>https://www.sosyaltv.com.tr/yazi</link><pubDate>Wed, 16 Dec 2026 10:00:00 +0300</pubDate></item></channel></rss>')
        with patch.object(bursa, 'xml', return_value=root), patch.object(bursa, 'page', side_effect=bursa.subprocess.CalledProcessError(22,'curl')):
            self.assertEqual(bursa.run(('sosyaltv.com.tr','yazarlar')), 'partial')
        self.assertEqual(len(bursa.read(Path('sosyaltv-yazarlar.xml'))), 1)


if __name__ == '__main__':
    unittest.main()
