"""Filter the original public bulletin into P3 and alternative recruitment notices."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from email.utils import parsedate_to_datetime
from html import unescape
import json
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
from threading import Event
from urllib.parse import urljoin, urlsplit
from xml.etree import ElementTree as ET

from job_common import NOW, ZONE, READ_ERRORS, Post, deadline, document, get, parts, write_feed
from job_rules import P3, HIGH, LOW, EDU, DRIVING, LICENSE, SHIFT, EXPERIENCE, evaluate, fold

HOME = 'https://kariyerkapisi.gov.tr/isealim'
LOCAL = 'https://www.iskur.gov.tr/ilanlar/kurumdisi-kamu-isci-alim-ilanlari/?idId=bursa&il=Bursa'
INDEX = 'https://kamukusu.com/kpsssiz-ilanlar/'
OFFICIAL = {'www.resmigazete.gov.tr', 'www.iskur.gov.tr', 'kamuilan.sbb.gov.tr',
            'yerelyonetimler.csb.gov.tr', 'kariyerkapisi.gov.tr'}
OFFICE = re.compile(r'\b(?:buro (?:personel|gorevlisi|isci|memur|eleman)|ofis (?:personel|eleman)|'
                    r'idari (?:personel|isler)|veri hazirlama|bilgisayar isletmen|insan kaynaklari|'
                    r'sosyal yardim ve inceleme gorevlisi|muhasebe (?:eleman|personel)|'
                    r'evrak kayit|danisma (?:gorevlisi|personel)|cagri merkezi|arsiv eleman|sekreter\b)')
FREE = re.compile(r"kpss(?:'?(?:siz|ye gerek yok)| (?:puani |sarti |kosulu )?(?:yok|aranma|aranmi|aranmay))")
kar_blocked, sbb_blocked = Event(), Event()
# Reviewed against https://hacibayram.edu.tr/personel/sozlesmeli-personel-4b-alim-ilani24122026
# Keep the individual row and expiry for this scan, which has an unreliable text layer.
AHBV = 'https://kariyerkapisi.gov.tr/IlanDetay?i=2f71ddf4-5d58-4620-8349-564d96047364'
AHBV_PDF = 'https://www.resmigazete.gov.tr/ilanlar/eskiilanlar/2026/12/20261224-4-15.pdf'


def reviewed(now):
    start = datetime(2026, 12, 24, 9, tzinfo=ZONE)
    if start <= now <= datetime(2027, 1, 7, 13, tzinfo=ZONE):
        return [Post(AHBV, 'Ankara | Ankara Hacı Bayram Veli Üniversitesi — Büro personeli BP02 (2 kişi)',
                     'Son başvuru 07.01.2027 13.00 · 4/B · 2026 KPSS P3 en az 60. Çalışma Ekonomisi ve Endüstri İlişkileri kabul ediliyor. '
                     'Örgün yükseköğretimde aktif veya pasif kayıt olmamalı. Yalnız bir pozisyona başvurulabilir. Genel şartları inceleyin.',
                     'Diğer iller / genel', start)]
    return []


def pdf_text(raw, local):
    text = subprocess.run(['pdftotext', '-layout', '-', '-'], input=raw, capture_output=True,
                          timeout=13, check=True).stdout.decode('utf8', 'replace')
    short = len(fold(text)) < 380
    if not local and re.search(r'(?:ogretim (?:elemani|uyesi)|akademik personel|arastirma gorevlisi)', fold(text[:360])):
        return text
    if not short and not (local and len(fold(text)) < 650):
        return text
    with TemporaryDirectory() as folder:
        base = str(Path(folder) / 'sheet')
        subprocess.run(['pdftoppm', '-f', '1', '-l', '3', '-scale-to', '1700', '-png', '-', base],
                       input=raw, capture_output=True, timeout=18, check=True)
        for page in sorted(Path(folder).glob('sheet-*.png')):
            p = subprocess.run(['tesseract', str(page), 'stdout', '-l', 'tur', '--psm', '6'],
                               capture_output=True, timeout=15, check=True)
            text += '\n' + p.stdout.decode('utf8', 'replace')
    return text


def parse_end(s):
    m = re.search(r'(?:son basvuru(?: tarihi)?|basvuru bitis(?: tarihi)?|basvurularin bitis tarihi)'
                  r'\s*[:/-]?\s*(\d\d[./-]\d\d[./-]20\d\d(?:\s+(?:saat\s*)?\d\d[.:]\d\d)?)', fold(s))
    return deadline(m[1]) if m else None


def alternative(s, local=False):
    t = fold(s)
    if re.search(r'\b(?:insan kaynaklari|idari isler|buro|ofis|muhasebe)\s+(?:mudur|yonetici|sef|direktor|amir)', t):
        return False
    if not OFFICE.search(t) or (not local and not FREE.search(t)):
        return False
    if not FREE.search(t) and re.search(r'kpss|kamu personeli secme|p\s*9[34]\b', t):
        return False
    if any(pattern.search(t) for pattern in (SHIFT, DRIVING, LICENSE, EXPERIENCE)):
        return False
    if re.search(r'ikamet (?:ediyor|etmis|etmek|ediyor olmak)|ilce (?:sinirlari|geneli)', t) and not local:
        return False
    return not re.search(r'\b(?:ogretim uyesi|ogretim elemani|arastirma gorevlisi|temizlik gorevlisi|zabita memuru|itfaiye eri)', t[:310])


def positions(link, title, when):
    guid = link.split('?i=')[-1]
    if not re.fullmatch(r'[0-9a-fA-F-]{36}', guid):
        return

    def read(endpoint):
        return json.loads(get('https://api.kariyerkapisi.gov.tr/api/' + endpoint,
                              json.dumps({'ilanGuid': guid})))

    def body(obj):
        return re.sub(r'<[^>]+>', ' ', unescape(obj.get('ilanMetni') or ''))

    rows = read('altilan/GetAltIlanInfoByIlanIdPublic')
    if not isinstance(rows, list):
        raise ValueError('Invalid positions')
    if not any(EDU.search(fold(body(r))) or OFFICE.search(fold(body(r))) for r in rows):
        return
    main = read('ilan/GetIlanPreviewPublic')
    end = datetime.fromisoformat(main['bitTarih'])
    end = end.astimezone(ZONE) if end.tzinfo else end.replace(tzinfo=ZONE)
    if end < NOW:
        return
    general = fold(body(main))
    if HIGH.search(general) and not LOW.search(general):
        return
    common = re.search(r'(?<!on )\blisans mezunlari icin\b.{0,65}?(?:kpss\s*)?p\s*0?3\b', general)
    found = []
    for r in rows:
        s = body(r)
        if common and not P3.search(fold(s)) and not re.search('p9[34]|on ?lisans|ortaogretim', fold(s)):
            s += ' ' + common[0]
        match = evaluate(s)
        if match:
            cities = list(dict.fromkeys(c.get('il') for c in r.get('kontenjanList') or [] if c.get('il')))
            found.append(' '.join([r.get('ilanBaslik') or title, ', '.join(cities), match]))
    if found:
        return pack('p3', link, title, ' | '.join(found), end, when)
    if alternative(body(main)):
        return pack('alt', link, title, 'Puan ve ikamet şartlarını resmî ilandan kontrol et', end, when)


def pack(channel, link, title, summary, end, when):
    prefix = 'Son başvuru ' + end.strftime('%d.%m.%Y %H.%M') + ' · ' if end else ''
    local = bool(re.search(r'\bbursa\b', fold(title + ' ' + summary)))
    return channel, Post(link, ('★ Bursa | ' if local else '') + title, prefix + summary,
                         'Bursa' if local else 'Diğer iller / genel', when, int(local))


def extract(item):
    link, title = item.findtext('link', ''), item.findtext('title', '')
    source, note = item.findtext('category', ''), item.findtext('description', '')
    if link in {AHBV, AHBV_PDF} or not link.startswith('https://') or urlsplit(link).hostname not in OFFICIAL:
        return
    when = parsedate_to_datetime(item.findtext('pubDate'))
    local = source == 'İŞKUR Bursa'
    end = deadline(note) if local else None
    if (end and end < NOW) or (not end and NOW - when > timedelta(days=16)):
        return
    if source == 'Kariyer Kapısı':
        if not note.startswith(('B Grubu', 'Sözleşmeli Personel', 'İşçi')) or kar_blocked.is_set():
            return
        return positions(link, title, when)
    if source == 'Kamu İlan' and (sbb_blocked.is_set() or not re.search(
            'memur|buro|veri hazirlama|lisans mezunu|sozlesmeli personel|bilgisayar isletmeni', fold(title))):
        return
    if local and re.search(r'itfaiye|zabita|sofor|temizlik', fold(title)):
        return
    try:
        raw = get(link)
    except subprocess.CalledProcessError as error:
        # Do not retry HTTP access denials. Retry only a transient transport failure.
        if error.returncode not in (6, 7, 18, 28, 52, 56):
            raise
        raw = get(link)
    if raw.startswith(b'%PDF'):
        text = pdf_text(raw, local)
    else:
        text = ' '.join(parts(document(raw)))
    if len(fold(text)) < 80 or 'aradiginiz sayfa bulunamadi' in fold(text):
        raise ValueError('Unreadable notice')
    end = parse_end(text) or end
    if end and end < NOW:
        return
    label = evaluate(text)
    if label:
        return pack('p3', link, title, label + ' · ' + note, end, when)
    if alternative(text, local):
        summary = 'Büro ve idari işler · KPSS, görev yeri ve ikamet koşullarını resmî belgeden doğrula'
        return pack('alt', link, title, summary, end, when)
    return 'read', source


def extra_jobs():
    # Follow only the public office announcements with a dated summary and a public source.
    doc = document(get(INDEX))
    urls = {}
    for a in doc.xpath('//a[@href]'):
        url = urljoin(INDEX, a.get('href'))
        caption = ' '.join(parts(a)).split(':')[0]
        if url.startswith('https://kamukusu.com/ilan/') and OFFICE.search(fold(caption)) and FREE.search(fold(caption)):
            urls[url] = caption
    results = []
    for url, caption in urls.items():
        try:
            detail = document(get(url))
            rows = parts(detail)
            txt = ' '.join(rows)
            m = re.search(r'son basvuru\s*:?\s*(\d\d\.\d\d\.20\d\d)', fold(txt))
            end = deadline(m[1]) if m else None
            if not end or end.date() < NOW.date():
                continue
            body = txt.split('İlan Özeti')[-1].split('Benzer İlanlar')[0]
            if not alternative(caption + ' ' + body):
                continue
            links = [a.get('href') for a in detail.xpath('//a[@href]') if
                     a.get('href').startswith('https://www.iskur.gov.tr/medya/')]
            if not links:
                continue
            if end.date() == NOW.date():
                cutoff = parse_end(body)
                if not cutoff or cutoff < NOW or (cutoff.hour, cutoff.minute) == (23, 59):
                    continue
                end = cutoff
            results.append(Post(links[0], caption,
                                'Son başvuru ' + end.strftime('%d.%m.%Y' if end.hour == 23 and end.minute == 59 else '%d.%m.%Y %H.%M') +
                                ' · Kamukuşu özetine göre KPSS şartı yok. İl, ikamet ve başvuru saatini İŞKUR belgesinden doğrula.',
                                'İŞKUR / diğer iller'))
        except READ_ERRORS:
            print('::warning::Bir kurum dışı duyurunun ayrıntısı okunamadı')
    print('Ek ilanlar', len(urls), 'eşleşme', len(results))
    return results


def build():
    items = ET.parse('kamu.xml').findall('channel/item')
    primary, other = reviewed(NOW), []
    failed, counts, errors = set(), Counter(), Counter()

    def safe(item):
        try:
            return extract(item)
        except READ_ERRORS as exc:
            reason = type(exc).__name__
            if isinstance(exc, subprocess.CalledProcessError):
                reason = f'{exc.cmd[0]} {exc.returncode}'
            return 'error', (item.findtext('link'), item.findtext('category'), reason)

    with ThreadPoolExecutor(4) as pool:
        for result in pool.map(safe, items):
            if not result:
                continue
            key, value = result
            if key == 'error':
                link, group, error = value
                errors[group, error] += 1
                failed.add(link)
                if group == 'Kariyer Kapısı':
                    kar_blocked.set()
                    failed.add('kariyerkapisi.gov.tr')
                if group == 'Kamu İlan':
                    sbb_blocked.set()
                    failed.add('kamuilan.sbb.gov.tr')
            elif key == 'read':
                counts[value] += 1
            elif key == 'p3':
                primary.append(value)
                counts[key] += 1
            elif key == 'alt':
                other.append(value)
                counts[key] += 1
    print('Belgeler', dict(counts))
    if errors:
        print('::warning::Okunamayan kamu kaynakları', dict(errors))
    if not counts:
        raise SystemExit('Resmî ilan metinlerine erişilemedi. Önceki dosyalar korunuyor.')
    try:
        other.extend(extra_jobs())
    except READ_ERRORS as exc:
        print('::warning::Ek kamu kaynağı okunamadı', type(exc).__name__)
    # Remove the former overly broad match during migration, even if the document is unavailable.
    failed.discard('https://www.resmigazete.gov.tr/ilanlar/eskiilanlar/2026/12/20261219-4-12.pdf')
    write_feed('kamu-p3.xml', 'Kamu | Lisans P3', HOME,
               'ÇEKO ve genel lisans için ön eleme. Bursa önceliklidir. Resmî metinden puanı ve diğer koşulları doğrulayın.',
               primary, failed, stale_hours=15*24)
    taken = {r.url for r in primary}
    write_feed('kamu-alternatif.xml', 'Kamu | Alternatif alımlar', LOCAL,
               'Bursa kurum dışı alımları ve KPSS şartı aranmayan büro duyuruları. Belediye şirketleri memur kadrosu olmayabilir.',
               [r for r in other if r.url not in taken], failed - taken)


if __name__ == '__main__':
    build()
