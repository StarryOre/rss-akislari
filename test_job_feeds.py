import unittest
from tempfile import TemporaryDirectory
from pathlib import Path
from unittest.mock import patch
from datetime import timedelta
from xml.etree import ElementTree as ET

from job_rules import evaluate, private_flags
from job_common import NOW, Post, write_feed
from private_jobs import remote_job, detail


class Screening(unittest.TestCase):
    def test_general_and_specific_degrees(self):
        for degree in ['4001', '4429', 'Herhangi bir lisans programından', 'Çalışma Ekonomisi']:
            self.assertIsNotNone(evaluate('2026 KPSS P3 en az 60 puan ' + degree))
        for text in ['KPSS P3 60 Psikoloji, Sosyoloji lisans programlarının birinden mezun olmak',
                     '2026 KPSSP3 70 Çalışma Ekonomisi', 'P3 80 Herhangi bir lisans',
                     'P93 60 Çalışma Ekonomisi', 'P3 60 4001 B sınıfı sürücü belgesi',
                     '2024 KPSS P3 ÇEKO en az 60 puan']:
            self.assertIsNone(evaluate(text), text)

    def test_multiple_rows(self):
        self.assertIsNone(evaluate('P3 60 mühendislik lisans programlarının birinden mezun. ' +
                                   ('x ' * 160) + '4429 P3 75 puan'))
        self.assertTrue(evaluate('Çalışma Ekonomisi ve Endüstri İlişkileri mezunu. ' +
                                 ('x ' * 160) + ' Tüm pozisyonlar için en az 60 puan. '
                                 'Lisans mezunları için 2026 KPSS (B) Grubu KPSSP3 puanı.'))

    def test_reject(self):
        for s in ['En az 5 yıl tecrübeli adaylar', 'B sınıfı ehliyet sahibi',
                  '2-4 yıl deneyimli', 'Vardiyalı çalışabilen', 'Başvuru Kapsamı: İlçe Geneli',
                  'Üniversite öğrencisi olan']:
            self.assertIsNone(private_flags('Büro Memuru', 'Bursa', s), s)
        self.assertIsNone(private_flags('İK Stajyeri', 'Bursa', ''))
        self.assertIsNone(private_flags('Ofis Elemanı', 'İnegöl', ''))
        self.assertIsNone(private_flags('Çay ve Temizlik', 'Kestel', 'Ofis elemanı'))

    def test_warning(self):
        self.assertIn('Başlangıç düzeyine açık', private_flags('İK Asistanı', 'Kestel', '0-1 yıl deneyimli'))
        self.assertIn('Excel düzeyine bak', private_flags('Bordro Personeli', 'Bursa', 'İleri düzey Excel'))

    def test_office(self):
        html = """<h1>İnsan Kaynakları Elemanı</h1><p>Şirket</p><p>Tam Zamanlı</p><p>Osmangazi</p>
        <b>Son başvuru</b><div>12.03.2099</div><h2>İş tanımı</h2><p>Personel devam takip işleri ve
        evrak dosyalama. Tecrübe Gerekmiyor</p><h2>Firma</h2>"""
        with patch('private_jobs.get', return_value=html.encode()):
            p = detail('https://example.org/1', 'Bursa İş Ofisi', [])
            self.assertIn('Osmangazi', p.title)
            self.assertIn('12.03.2099', p.info)

    def test_remote(self):
        j = dict(categories=dict(location='Remote in Turkey'), text='Text validation (Turkish)',
                 hostedUrl='https://jobs.lever.co/example/2', descriptionPlain='Freelance project')
        self.assertIn('Proje', remote_job('X', j).title)
        j['categories']['location'] = 'Remote in California'
        self.assertIsNone(remote_job('X', j))

    def test_rss(self):
        with TemporaryDirectory() as folder:
            p = str(Path(folder) / 'test.xml')
            url = 'https://example.org/1'
            a = Post(url, 'A & B', 'Özet', 'Bursa', NOW-timedelta(days=1))
            write_feed(p, 'Test', url, 'Test', [a, a])
            original = ET.parse(p).findall('channel/item')
            self.assertEqual(len(original), 1)
            write_feed(p, 'Test', url, 'Test', [Post(url, 'Yeni', 'Özet', 'Bursa')])
            write_feed(p, 'Test', url, 'Test', [], {url})
            for key in ['guid', 'pubDate']:
                self.assertEqual(ET.parse(p).findtext('channel/item/' + key), original[0].findtext(key))
            write_feed(p, 'Test', url, 'Test', [])
            self.assertIsNone(ET.parse(p).find('channel/item'))
