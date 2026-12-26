import unittest
from unittest.mock import patch
from private_jobs import detail, listings


class PrivateListingTests(unittest.TestCase):
    def test_district(self):
        url = 'https://www.islerburada.org/ilan/iskur/123/ofis'
        page = ('<h1>Ön Muhasebeci</h1><div>İlan koşulları ve avantajları</div>'
                '<p>08:30–18:30 Çalışma saatleri</p><p>İşyeri: Osmangazi</p>'
                '<p>Alım yapılan ilçeler: Osmangazi, Yıldırım</p><h2>İş tanımı</h2>'
                '<p>Yetiştirilmek üzere ofis elemanı</p><h2>İlan bilgileri</h2>')

        def parse(text):
            with patch('private_jobs.get', return_value=text.encode()):
                return detail(url, 'İşler Burada', ['Ön Muhasebeci', 'Örnek Ltd.'])

        p = parse(page)
        self.assertIn('08:30', p.info)
        self.assertIn('Başlangıç düzeyine açık', p.info)
        for bad in [page.replace(', Yıldırım', ''), page + ' Başvuru kapandı', page + ' Ehliyet şartı', page + ' Cinsiyet Yalnız kadın',
                    page.replace('Ön Muhasebeci', 'Almanca Bilen Müşteri Hizmetleri Temsilcisi')]:
            self.assertIsNone(parse(bad))

    def test_icon(self):
        html = '<a href="/is-ilani/test-1"><h2>Ofis Görevlisi</h2><i>accessible</i><p>Firma</p></a>'
        with patch('private_jobs.get', return_value=html.encode()):
            self.assertFalse(listings('https://example.org', ('Kariyer.net', '/is-ilani/')))
