"""Public Bursa event calendars. All displayed times are local to Türkiye."""
import json
import re
from collections import defaultdict
from datetime import datetime, timedelta
from urllib.parse import urljoin
from zoneinfo import ZoneInfo
from lxml import html as H

from bursa_dedup import MONTHS, MONTH_NUMBER, norm

TZ = ZoneInfo('Europe/Istanbul')
CALENDARS = {
    'bbb': ('Bursa Büyükşehir', 'https://www.bursa.bel.tr/etkinlik/takvim.ics'),
    'nil': ('Nilüfer Belediyesi', 'https://www.nilufer.bel.tr/etkinlikler'),
    'yil': ('Yıldırım Belediyesi', 'https://www.yildirim.bel.tr/etkinlikler.html'),
    'osm': ('Osmangazi Belediyesi', 'https://www.osmangazi.bel.tr/etkinlikler'),
    'bino': ('Biletino', 'https://biletino.com/tr/city/bursa/'),
    'bt': ('Bilet Takvimi', 'https://bilettakvimi.com/takvim/bursa/ay/'),
}


def clean(text):
    return ' '.join((text or '').split())


def parts(node):
    return [clean(t) for t in node.itertext() if clean(t)]


def day_of(day, month, year):
    return datetime(int(year), MONTH_NUMBER[norm(month)], int(day)).date()


def local_time(value):
    stamp = datetime.fromisoformat(value)
    return stamp.astimezone(TZ) if stamp.tzinfo else stamp.replace(tzinfo=TZ)


def municipal(raw, today):
    # iCalendar folds long lines. Unfold before decoding, including split UTF-8.
    text = re.sub(rb'\r?\n[ \t]', b'', raw).decode('utf8')
    if 'END:VCALENDAR' not in text:
        raise ValueError('Incomplete city calendar')
    sessions = defaultdict(set)
    for block in text.split('BEGIN:VEVENT')[1:]:
        fields = {}
        for line in block.split('END:VEVENT')[0].splitlines():
            tag, _, value = line.partition(':')
            fields[tag.split(';')[0]] = re.sub(r'\\([nN,;\\])', lambda m: ' ' if m[1] in 'nN' else m[1], value)
        url = fields.get('URL', '').strip()
        title = clean(fields.get('SUMMARY'))
        if not url.startswith('https://www.bursa.bel.tr/etkinlik/') or not title or fields.get('STATUS') == 'CANCELLED':
            continue
        try:
            start = local_time(fields['DTSTART'])
            end = local_time(fields.get('DTEND', fields['DTSTART']))
        except (ValueError, KeyError):
            continue
        # An all-day DTEND is exclusive.
        through = (end - timedelta(seconds=1)).date() if end > start else start.date()
        if through < today:
            continue
        when = start.strftime('%d.%m.%Y')
        if through > start.date():
            when += ' – ' + through.strftime('%d.%m.%Y')
        elif 'T' in fields['DTSTART']:
            when += start.strftime(' %H:%M')
        venue = clean(fields.get('LOCATION')) or 'Mekân belirtilmedi'
        sessions[url, title, venue].add((start, when))
    for (url, title, venue), times in sessions.items():
        # Keep every session on the organizer's single booking page.
        yield url, title, ' · '.join([', '.join(t for _, t in sorted(times)), venue])


def ticket_calendar(raw, today):
    doc = H.fromstring(raw.decode('utf8'))
    names = {}
    for node in doc.xpath('//script[@type="application/ld+json"]'):
        try:
            data = json.loads(node.text or '')
        except ValueError:
            continue
        if not isinstance(data, dict) or data.get('@type') != 'ItemList':
            continue
        for item in data.get('itemListElement', []):
            names[item.get('url')] = item.get('name')
    seen = set()
    for a in doc.xpath('//a[starts-with(@href,"/bursa/")]'):
        link = urljoin(CALENDARS['bt'][1], a.get('href'))
        if link not in names or not names[link]:
            continue
        card = ' '.join(parts(a))
        match = re.search(r'(\d\d\.\d\d\.20\d\d)\s+(\d\d:\d\d)\s+(.+)', card)
        if not match:
            continue
        day = datetime.strptime(match[1], '%d.%m.%Y').date()
        if day < today or (link, match[1], match[2]) in seen:
            continue
        venue = re.split(r'\s+(?=\d[\d.,]*(?:\s*-\s*[\d.,]+)?\s*(?:₺|TL)|Ücretsiz)', match[3])[0]
        seen.add((link, match[1], match[2]))
        yield link, names[link], f'{match[1]} {match[2]} · {venue}'


def local_cards(code, raw, today):
    doc = H.fromstring(raw.decode('utf8'))
    base = CALENDARS[code][1]
    found = False
    for a in doc.xpath('//a[@href]'):
        link = urljoin(base, a.get('href'))
        prefix = '/tr/e-' if code == 'bino' else '/etkinlik/'
        if not link.startswith(urljoin(base, prefix)):
            continue
        p = parts(a)
        if not p:
            continue
        venue = ''
        clock = ''
        try:
            if code == 'yil':
                if 'event-calendar__row' not in a.get('class', '') or len(p) < 7:
                    continue
                day = day_of(*p[:3])
                title, venue = p[-2:]
                clock = re.search(r'\d{1,2}:\d\d', p[-3])
                clock = clock[0] if clock else ''
            elif code == 'nil':
                title = clean(a.text_content())
                for parent in list(a.iterancestors())[:6]:
                    card = ' '.join(parts(parent))
                    dates = re.findall(r'(\d\d\.\d\d\.20\d\d)\s*\|\s*(\d\d:\d\d)', card)
                    if dates:
                        break
                if len(dates) != 1:
                    continue
                day = datetime.strptime(dates[0][0], '%d.%m.%Y').date()
                clock = dates[0][1]
            elif code == 'osm':
                match = re.fullmatch(r'(\d{1,2})\s*[-–]\s*(\d{1,2}) (\w+) (20\d\d)', p[-1])
                if not match:
                    continue
                day = day_of(*match.group(2,3,4))
                if day > today + timedelta(days=180):
                    continue
                title = clean(a.get('title') or a.xpath('string(.//img/@alt)'))
                if len(title) < 12 or norm(title) == norm(p[0]):
                    title = re.sub(r'-20\d\d-\d\d-\d\d-\d+$', '', link.rstrip('/').split('/')[-1]).replace('-', ' ').capitalize()
                if match[1] != match[2]:
                    title += ' (' + p[-1] + ')'
            elif code == 'bino':
                if len(p) < 3 or 'bursa' not in norm(p[-1]).split() or 'event-url' not in a.get('class', ''):
                    continue
                match = re.match(r'(\d{1,2}) (\w+)(?: (20\d\d))?', p[1])
                if not match:
                    continue
                month = MONTH_NUMBER[norm(match[2])]
                year = int(match[3] or today.year + (month < today.month - 5))
                day = day_of(match[1], match[2], year)
                if day > today + timedelta(days=180):
                    continue
                title, venue = p[0], p[-1].replace('\u0307', '')
            else:
                continue
        except (KeyError, ValueError):
            continue
        found = True
        if day >= today:
            when = day.strftime('%d.%m.%Y') + (' ' + clock if clock else '')
            yield link, title, when + (' · ' + venue if venue else '')
    if not found:
        raise ValueError('No dated event cards: ' + code)


def events(code, get, today):
    base = CALENDARS[code][1]
    if code == 'bt':
        # Collect both months as one unit so a failed download keeps cached listings.
        first = today.replace(day=1)
        for month in (first, (first + timedelta(days=32)).replace(day=1)):
            url = f'{base}{MONTHS[month.month-1]}-{month.year}'
            yield from ticket_calendar(get(url), today)
    elif code == 'bbb':
        yield from municipal(get(base), today)
    else:
        yield from local_cards(code, get(base), today)
