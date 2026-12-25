"""Offline regression tests. Run with python3 -m unittest -v test_bursa_dedup."""
import hashlib
import html
import io
import json
import os
import unittest
from contextlib import redirect_stdout
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from lxml import etree as E, html as H

import feeds
from bursa_dedup import (
    expand_old, grouped, guid, load_sources, members, merge_bursa,
    put_source_row, same_listing, signature, stamp,
)

STAMP = "Wed, 16 Dec 2026 00:56:56 +0300"
EARLY = "Wed, 16 Dec 2026 00:56:06 +0300"
LATE = "Thu, 17 Dec 2026 13:28:34 +0300"
NOW = datetime(2026, 12, 17, 20, tzinfo=feeds.now.tzinfo)
BAOB = "Bursa BAOB Sahne"
ORHAN = "Merinos AKKM Orhangazi Salonu"
OSMAN = "Merinos AKKM Osmangazi Salonu"
SLUG = "bursa-etkinlik"
TITLE, ACTIVE = feeds.groups[SLUG]
# Replay the original source set for the migration fixtures.
KEYS = ACTIVE + ' bub'
FILE = Path(SLUG + ".xml")


def item(site, info, name="Konser", url=None, seen=STAMP):
    url = url or "https://example.org/" + site.replace(" ", "-")
    key = hashlib.sha256((site + "|" + url).encode()).hexdigest()
    node = E.Element("item")
    for tag, value in (
        ("title", site + " — " + name), ("link", url), ("guid", key),
        ("pubDate", seen), ("category", site), ("description", html.escape(info)),
    ):
        E.SubElement(node, tag).text = value
    node.find("guid").set("isPermaLink", "false")
    return node


def mapping(items):
    return {guid(i): i for i in items}


def hrefs(node):
    fragment = H.fragment_fromstring(node.findtext("description"), create_parent=True)
    return fragment.xpath(".//a/@href")


# The eight listings in the 17 December 2026 feed, with their original URL hashes.
MER = "https://www.merinosakkm.com/etkinlik-detay/"
BIL = "https://biletinial.com/tr-tr/"
PAIRS = [
    (item("Merinos AKKM", "TİYATRO · 12.01.2027", "Baba - Haluk Bilginer", MER + "106/baba-haluk-bilginer"),
     item("Biletinial", "12 Ocak 2027 · Merinos AKKM - Orhangazi Salonu · Tiyatro", "Baba", BIL + "tiyatro/baba-oyunu")),
    (item("Merinos AKKM", "TİYATRO · 16.01.2027", "Bulaşıkçılar", MER + "102/bulasikcilar"),
     item("Biletinial", f"16 Ocak 2027 · {ORHAN} · Tiyatro", "Bulaşıkçılar", BIL + "tiyatro/bulasikcilar")),
    (item("Merinos AKKM", "TİYATRO · 27.01.2027", "7 Kocalı Hürmüz Müzikali", MER + "110/7-kocali-hurmuz-muzikali"),
     item("Biletinial", f"27 Ocak 2027 · {OSMAN} · Tiyatro", "7 Kocalı Hürmüz Müzikali", BIL + "tiyatro/7-kocali-hurmuz-muzikali")),
    (item("Bubilet", f"20 Aralık Paz 20:00 · {BAOB}", "Yeni Türkü Konseri",
          "https://www.bubilet.com.tr/bursa/etkinlik/-yeni-turku-konseri--", EARLY),
     item("Biletinial", f"20 Aralık · {BAOB} · Müzik", "Yeni Türkü Konseri", BIL + "muzik/yeni-turku-fthaydnypm")),
]
REAL = [entry for pair in PAIRS for entry in pair]


class DedupTests(unittest.TestCase):
    def test_real_eight_to_four_and_preserve_history(self):
        old = mapping(REAL)
        merged = merge_bursa(old, old)
        self.assertEqual(len(merged), 4)
        self.assertEqual(set(expand_old(merged)), set(old))
        for a, b in PAIRS:
            event = merged[guid(a)]
            self.assertEqual(set(mapping(members(event))), {guid(a), guid(b)})
            self.assertEqual(stamp(event), min(stamp(a), stamp(b)))
            self.assertCountEqual(hrefs(event), [a.findtext("link"), b.findtext("link")])

    def test_idempotent_xml_roundtrip(self):
        first = merge_bursa(mapping(REAL), mapping(REAL))
        root = E.Element("channel")
        root.extend(first.values())
        prior = mapping(E.fromstring(E.tostring(root)).findall("item"))
        second = merge_bursa(expand_old(prior), prior)
        self.assertEqual([E.tostring(i) for i in first.values()], [E.tostring(i) for i in second.values()])

    def test_different_days(self):
        a = item("Bubilet", "20 Aralık 20:00 · Salon")
        b = item("Biletinial", "21 Aralık 20:00 · Salon")
        self.assertEqual(len(grouped([a, b])), 2)

    def test_different_times(self):
        a = item("Bubilet", "20 Aralık 20:00 · Salon")
        b = item("Biletinial", "20 Aralık 21:00 · Salon")
        self.assertEqual(len(grouped([a, b])), 2)

    def test_unknown_time_not_bridge(self):
        a = item("Bubilet", "20 Aralık 20:00 · Salon")
        b = item("Biletinial", "20 Aralık 21:00 · Salon")
        c = item("Visit Bursa", "20 Aralık · Salon")
        self.assertEqual(len(grouped([a, b, c])), 3)

    def test_multiple_times_preserved(self):
        a = item("Bubilet", "20 Aralık 19:00, 21:45 · Salon")
        b = item("Biletinial", "20 Aralık · Salon")
        c = item("Biletix", "20.12.2026 21:45 · Salon")
        self.assertEqual(len(grouped([a, b, c])), 3)
        self.assertEqual(signature(a).times, ("19:00", "21:45"))

    def test_date_lists_and_ranges_not_flattened(self):
        a = item("Biletinial", "20, 21 Aralık · Salon")
        b = item("Bubilet", "20 Aralık 20:00 · Salon")
        c = item("Visit Bursa", "20 Aralık – 21 Aralık · Salon")
        self.assertEqual(len(grouped([a, b, c])), 3)

    def test_different_halls(self):
        a = item("Bubilet", f"12 Ocak 2027 · {ORHAN}")
        b = item("Biletinial", f"12 Ocak 2027 · {OSMAN}")
        c = item("Merinos AKKM", "TİYATRO · 12.01.2027")
        self.assertEqual(len(grouped([a, b, c])), 3)

    def test_turkish_normalization_and_rollover(self):
        a = item("Bubilet", "16 Ocak Cts 20:00 · Merinos AKM - Orhangazi Salonu", "BULAŞIKÇILAR")
        b = item("Biletinial", f"16.01.2027 20:00 · {ORHAN}", "Bulaşıkçılar")
        self.assertEqual(signature(a).day, "2027-01-16")
        self.assertEqual(len(grouped([a, b])), 1)

    def test_provider_disappears_and_returns(self):
        first, second = PAIRS[-1]
        initial = mapping([first, second])
        merged = merge_bursa(initial, initial)
        survivor = merge_bursa(mapping([second]), merged)
        self.assertEqual(set(survivor), {guid(first)})
        self.assertEqual(survivor[guid(first)].findtext("pubDate"), EARLY)
        self.assertEqual(set(expand_old(survivor)), {guid(second)})
        self.assertEqual(set(load_sources(survivor)[2]), set(initial))
        returned = merge_bursa(initial, survivor)
        self.assertEqual(set(returned), {guid(first)})
        self.assertEqual(len(members(returned[guid(first)])), 2)

    def test_all_providers_change_unique_identity(self):
        a = item("Bubilet", "20 Aralık 20:00 · Salon", seen=EARLY)
        b = item("Biletinial", "20 Aralık 20:00 · Salon", seen=LATE)
        new = merge_bursa(mapping([b]), mapping([a]))
        self.assertEqual(set(new), {guid(a)})
        self.assertEqual(new[guid(a)].findtext("pubDate"), EARLY)

    def test_same_source_distinct_rows(self):
        a = ("https://example.org/a", "Konser", "20 Aralık 20:00 · Salon", "Bubilet")
        b = (a[0], a[1], "20 Aralık 21:00 · Salon", a[3])
        rows, reverse = {}, {}
        for r in [a, b, a, b]:
            put_source_row(rows, "a", r)
        for r in [b, a, b, a]:
            put_source_row(reverse, "a", r)
        self.assertEqual(rows, reverse)
        self.assertCountEqual(rows.values(), [a, b])

    def test_same_url_new_day_new_guid(self):
        a = item("Bubilet", "20 Aralık 20:00 · Salon", seen=EARLY)
        b = item("Bubilet", "21 Aralık 20:00 · Salon", seen=LATE)
        self.assertFalse(same_listing(a, b))
        new = merge_bursa(mapping([b]), mapping([a]))
        self.assertNotIn(guid(a), new)
        self.assertEqual(next(iter(new.values())).findtext("pubDate"), LATE)
        self.assertEqual(set(merge_bursa(mapping([b]), new)), set(new))

    def test_source_without_date_stays_separate(self):
        a = item("Bubilet", "20 Aralık 20:00 · Salon")
        b = item("Bursa’da Bu Hafta", "")
        c = item("Visit Bursa", "31 Şubat 2027 · Salon")
        self.assertEqual(len(grouped([a, b, c])), 3)

    def test_single_source_multiple_unknown_records(self):
        a = item("Biletinial", "20 Aralık · Salon")
        b = item("Biletinial", "20 Aralık · Salon", url="https://example.org/2")
        c = item("Bubilet", "20 Aralık · Salon")
        self.assertEqual(len(merge_bursa(mapping([a, b, c]), {})), 3)

    def test_new_guid_independent_of_provider_and_order(self):
        a = item("Bubilet", "20 Aralık 20:00 · Salon")
        b = item("Biletix", "20.12.2026 20:00 · Salon")
        key = set(merge_bursa(mapping([a]), {}))
        for data in [[b], [a, b], [b, a]]:
            self.assertEqual(set(merge_bursa(mapping(data), {})), key)

    def test_local_ticket_labels(self):
        for title, hall, alt, other in [
            ("Emre Aydın Konseri", OSMAN, "Emre Aydın", OSMAN),
            ("Demir Demirkan", "Hayal Kahvesi Bursa", "Demir Demirkan", "BURSA HAYAL KAHVESİ"),
            ("Jam Session Yılbaşı Özel", "Studyou Cafe", "Jam Session Yılbaşı Özel", "Bursa Studyou Sahne"),
            ("Samia - Tayyare Pazar Sineması", "Bursa Tayyare Kültür Merkezi",
             "Tayyare Pazar Sineması'nda bu hafta 'SAMIA'", "Tayyare Kültür Merkezi"),
        ]:
            with self.subTest(name=title):
                a = item("Biletinial", f"20 Aralık 20:00 · {hall}", title)
                b = item("Bilet Takvimi", f"20.12.2026 20:00 · {other}", alt)
                c = item("Bilet Takvimi", f"20.12.2026 22:00 · {other}", alt)
                self.assertEqual(len(grouped([a,b])), 1)
                self.assertEqual(len(grouped([a,c])), 2)

    def test_similar_titles_and_missing_venue(self):
        a = item("Bubilet", "20 Aralık · Salon", "Baba")
        b = item("Biletinial", "20 Aralık · Salon", "Kaç Baba Kaç")
        c = item("Visit Bursa", "20 Aralık · Bursa", "Baba")
        self.assertEqual(len(grouped([a, b, c])), 3)

    def test_link_escaping_and_xml_boundaries(self):
        a = item("Bubilet", "20 Aralık · A & B", url='https://example.org/?a="&b=1')
        b = item("Biletinial", "20 Aralık · A & B", url="https://example.org/2")
        event, = merge_bursa(mapping([a, b]), {}).values()
        self.assertCountEqual(hrefs(event), [a.findtext("link"), b.findtext("link")])
        self.assertFalse(event.findall(".//item"))
        self.assertEqual(len(event.findall(".//guid")), 1)

    def test_no_ambiguous_transfer_to_two_new_sessions(self):
        old = item("Biletinial", "20 Aralık · Salon", seen=EARLY)
        a = item("Bubilet", "20 Aralık 19:00 · Salon", seen=LATE)
        b = item("Biletix", "20 Aralık 21:00 · Salon", seen=LATE)
        current = merge_bursa(mapping([a, b]), mapping([old]))
        self.assertEqual(len(current), 2)
        self.assertNotIn(guid(old), current)


class PublisherTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(feeds.sources, {'bub': ('Bubilet', 'https://www.bubilet.com.tr/bursa')}))
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(directory.name)
        clock = patch.multiple(feeds, now=NOW, today=NOW.date(), cache=False)
        clock.start()
        self.addCleanup(clock.stop)
        rss = E.Element("rss", version="2.0")
        channel = E.SubElement(rss, "channel")
        for original in REAL:
            channel.append(E.fromstring(E.tostring(original)))
        FILE.write_bytes(E.tostring(rss))

    def publish(self, listings, failed=()):
        data = {k: None if k in failed else {} for k in KEYS.split()}
        codes = {feeds.sources[k][0]: k for k in data}
        for entry in listings:
            site = entry.findtext("category")
            data[codes[site]][guid(entry)] = (
                entry.findtext("link"), entry.findtext("title").removeprefix(site + " — "),
                html.unescape(entry.findtext("description")), site,
            )
        with redirect_stdout(io.StringIO()):
            feeds.publish(SLUG, TITLE, KEYS.split(), data)
        root = E.parse(str(FILE))
        self.assertEqual(root.findtext("channel/link"), feeds.sources["mer"][1])
        nodes = root.findall("channel/item")
        self.assertEqual(len(nodes), len(root.findall(".//item")))
        self.assertEqual(len(nodes), len(mapping(nodes)))
        return mapping(nodes)

    def test_migrate_republish_and_recover_outages(self):
        first = self.publish(REAL)
        self.assertEqual(set(first), {guid(a) for a, _ in PAIRS})
        raw = FILE.read_bytes()
        self.publish(reversed(REAL))
        self.assertEqual(FILE.read_bytes(), raw)
        down = self.publish([], failed=KEYS.split())
        self.assertEqual(set(down), set(first))
        self.assertEqual(set(expand_old(down)), set(mapping(REAL)))
        self.publish(REAL)
        self.assertEqual(FILE.read_bytes(), raw)

    def test_first_migration_when_oldest_listing_missing(self):
        a, b = PAIRS[-1]
        only = self.publish([b])
        self.assertEqual(set(only), {guid(a)})
        self.assertEqual(only[guid(a)].findtext("link"), b.findtext("link"))
        self.assertEqual(only[guid(a)].findtext("pubDate"), EARLY)
        self.assertEqual(set(expand_old(only)), {guid(b)})
        self.assertEqual(set(self.publish([a, b])), {guid(a)})

    def test_reused_url_creates_a_new_performance(self):
        old = PAIRS[-1][0]
        later = item("Bubilet", f"21 Aralık 20:00 · {BAOB}", "Yeni Türkü Konseri", old.findtext("link"))
        current = self.publish([later])
        self.assertNotIn(guid(old), current)
        self.assertEqual(stamp(next(iter(current.values()))), NOW)
        self.assertEqual(set(self.publish([later])), set(current))

    def test_title_correction_preserves_multiple_date_listing(self):
        url = BIL + "tiyatro/fazli-polat-saka-saka-stand-up"
        schedule = "27 Aralık, 27 Ocak 2027 · Podyum Sanat Mahal · Tiyatro"
        name = "Fazlı Polat - Şaka Şaka"
        old = item("Biletinial", schedule, name + " Stand-Up", url)
        rss = E.parse(str(FILE))
        rss.find("channel").append(old)
        rss.write(str(FILE))
        current = self.publish([item("Biletinial", schedule, name, url)])
        self.assertEqual(set(current), {guid(old)})
        self.assertEqual(current[guid(old)].findtext("pubDate"), STAMP)
        self.assertEqual(current[guid(old)].findtext("title"), "Biletinial — " + name)

    def test_same_schedule_different_providers_need_matching_title(self):
        a = item("Bubilet", "20 Aralık 20:00 · Salon", "Birinci")
        b = item("Biletinial", "20 Aralık 20:00 · Salon", "İkinci")
        self.assertFalse(same_listing(a, b))
        self.assertNotIn(guid(a), merge_bursa(mapping([b]), mapping([a])))

    def test_same_url_two_sessions_survive_collection(self):
        entries = [dict(cityName="Bursa", organizerUrl="muzik", seoUrl="test", name="Konser",
                        saloonName="Salon", categoryName="Konser", dateText="20 Aralık Paz " + t)
                   for t in ("19:00", "21:45", "19:00")]
        with patch.object(feeds, "get", return_value=json.dumps({"items": entries}).encode()):
            rows = feeds.fetch("bile3")
        data = {k: {} for k in KEYS.split()}
        data["bile3"] = rows
        with redirect_stdout(io.StringIO()):
            feeds.publish(SLUG, TITLE, KEYS.split(), data)
        events = E.parse(str(FILE)).findall("channel/item")
        self.assertEqual(len(mapping(events)), 2)
        self.assertCountEqual([signature(i).times for i in events], [("19:00",), ("21:45",)])

    def test_biletix_keeps_time_and_range(self):
        times = [int(NOW.replace(day=20, hour=h, minute=15).timestamp() * 1000) for h in (19, 21)]
        for end, expected in [(None, "20.12.2026 19:15"), (times[1], "20.12.2026 19:15 – 20.12.2026 21:15")]:
            event = dict(venueCity="Bursa", eventCode="TEST", eventName="Konser", venueName=BAOB,
                         firstPerformanceDate=times[0], lastPerformanceDate=end)
            raw = json.dumps({"event": event}, separators=(",", ":")).encode()
            with patch.object(feeds, "get", return_value=raw):
                row, = feeds.fetch("bix2").values()
            self.assertEqual(row[2], f"{expected} · {BAOB}")

    def test_biletinial_category_cannot_be_used_as_venue(self):
        entry = dict(cityName="Bursa", organizerUrl="muzik", seoUrl="test", name="Konser",
                     dateText="20 Aralık", saloonName=None, categoryName="Festival")
        with patch.object(feeds, "get", return_value=json.dumps({"items": [entry]}).encode()):
            row, = feeds.fetch("bile3").values()
        self.assertIsNone(signature(item(row[3], row[2])))

    def test_active_feed_limit_after_merge(self):
        many = [item("Bubilet", "20 Aralık · Salon", str(i), f"https://example.org/{i}") for i in range(401)]
        self.assertEqual(len(self.publish(many)), 400)

    def test_paused_provider_expires_after_show(self):
        self.assertNotIn('bub', ACTIVE.split())
        self.assertNotIn('hafta', ACTIVE.split())
        data = {k: {} for k in ACTIVE.split()}
        for day in (17, 20, 21):
            with patch.object(feeds, 'today', NOW.replace(day=day).date()), redirect_stdout(io.StringIO()):
                if day == 21:
                    data['mer'] = {guid(REAL[0]): (REAL[0].findtext("link"), "Baba", "TİYATRO · 12.01.2027", "Merinos AKKM")}
                feeds.publish(SLUG, TITLE, ACTIVE.split(), data)
            events = mapping(E.parse(str(FILE)).findall("channel/item"))
            self.assertEqual(guid(PAIRS[-1][0]) in events, day <= 20)

    def test_visit_without_venue(self):
        raw = '<a href="https://www.bursa.bel.tr/etkinlik/test"><i>Etkinlik</i><b>Aralık Takvimi</b><b>15 Kas 2026 – 1 Oca 2027</b></a>'
        with patch.object(feeds, 'get', return_value=('<div>'+raw+'</div>').encode()):
            row, = feeds.fetch('visit').values()
        self.assertEqual(row[1:3], ('Aralık Takvimi', '15 Kas 2026 – 1 Oca 2027'))

    def test_city_calendar_dates_and_shared_link(self):
        url = 'https://www.bursa.bel.tr/etkinlik/abcdef'
        raw = ('BEGIN:VCALENDAR\r\nBEGIN:VEVENT\r\nURL:' + url[:-2] +
               '\r\n ef\r\nSUMMARY:Konser\\, Bursa\r\nLOCATION:Salon\r\n'
               'DTSTART:20261220T170000Z\r\nDTEND:20261220T190000Z\r\nEND:VEVENT\r\n'
               'BEGIN:VEVENT\r\nURL:' + url + '2\r\nSUMMARY:Sergi\r\n'
               'DTSTART;VALUE=DATE:20261216\r\nDTEND;VALUE=DATE:20261221\r\n'
               'END:VEVENT\r\nEND:VCALENDAR')
        with patch.object(feeds, 'get', return_value=raw.encode()):
            city = feeds.fetch('bbb')
        self.assertEqual(len(city), 2)
        visitor = item('Visit Bursa', '20 Aralık · Salon', 'Konser, Bursa', url)
        self.assertEqual(city[guid(visitor)][1:3], ('Konser, Bursa', '20.12.2026 20:00 · Salon'))
        self.assertIn('16.12.2026 – 20.12.2026', list(city.values())[1][2])
        data = {k:{} for k in ACTIVE.split()}
        data['bbb'] = city
        data['visit'] = {guid(visitor): (url, 'Konser, Bursa', '20 Aralık · Salon', 'Visit Bursa')}
        with redirect_stdout(io.StringIO()):
            feeds.publish(SLUG, TITLE, ACTIVE.split(), data)
        seen = [i for i in E.parse(str(FILE)).findall("channel/item") if i.findtext('link') == url]
        self.assertEqual(len(seen), 1)
        self.assertIn('20:00', seen[0].findtext('description'))

    def test_bilet_takvimi(self):
        url = 'https://bilettakvimi.com/bursa/konser'
        data = json.dumps({'@type':'ItemList','itemListElement':[{'name':'Konser','url':url}]})
        card = '<a href="/bursa/konser"><b>Konser</b><i>20.12.2026 20:00</i><span>MERİNOS AKM - ORHANGAZİ SALONU</span><b>500 ₺</b></a>'
        raw = ('<script type="application/ld+json">' + data + '</script>' + card * 2).encode()
        with patch.object(feeds, 'get', return_value=raw) as get:
            row, = feeds.fetch('bt').values()
        self.assertTrue(get.call_args.args[0].endswith('ocak-2027'))
        self.assertEqual(row[2], '20.12.2026 20:00 · MERİNOS AKM - ORHANGAZİ SALONU')
        archived = item('Bubilet', '20 Aralık 20:00 · Merinos AKM Orhangazi Salonu')
        self.assertEqual(len(grouped([archived, item(row[3], row[2])])), 1)

    def test_district_cards(self):
        cards = {
            'nil': '<div>25.12.2026 | 19:00<h3><a href="/etkinlik/test">Festival</a></h3></div>',
            'yil': '<a href="/etkinlik/test" class="event-calendar__row"><b>27</b><b>Ara</b><b>2026</b><b>Tiyatro</b><b>Pazar · 14:00</b><b>Oyun</b><b>Salon</b></a>',
            'osm': '<a href="/etkinlik/yeni-yil-konseri-2026-12-24-1"><b>Konser</b><b>26 - 26 Aralık 2026</b></a>',
            'bino': '<a class="event-url" href="/tr/e-123/konser/"><b>Konser</b><b>17 Ocak Pazar</b><b>Osmangazi, Bursa</b></a>',
        }
        for key, card in cards.items():
            with self.subTest(key=key), patch.object(feeds,'get',return_value=('<div>'+card+'</div>').encode()):
                row, = feeds.fetch(key).values()
                self.assertIn('2027' if key=='bino' else '2026', row[2])

    def test_other_feeds_keep_original_identity(self):
        data = {"nuka": {"unchanged": ("https://example.org/test", "Konser", "20 Aralık · Salon", "Nuka Knights")}}
        with redirect_stdout(io.StringIO()):
            feeds.publish("nuka", "Nuka", ["nuka"], data)
        event = E.parse("nuka.xml").find("channel/item")
        self.assertEqual(guid(event), "unchanged")
        self.assertEqual(event.findtext("title"), "Konser")
        self.assertEqual(len(event), 6)


if __name__ == "__main__":
    unittest.main()
