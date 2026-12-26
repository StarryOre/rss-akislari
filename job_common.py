"""Small shared helpers for the employment feeds. All times are Istanbul time."""
from dataclasses import dataclass
from datetime import datetime, timedelta
from email.utils import format_datetime, parsedate_to_datetime
from hashlib import sha256
from html import escape
from pathlib import Path
import re
import subprocess
from urllib.parse import urlsplit
from xml.etree import ElementTree as ET
from zoneinfo import ZoneInfo

from lxml import html

ZONE = ZoneInfo('Europe/Istanbul')
NOW = datetime.now(ZONE)
READ_ERRORS = (subprocess.SubprocessError, ValueError, KeyError, TypeError, IndexError, OSError)


def get(url, data=None):
    cmd = ['curl', '-fsSL', '--proto', '=https', '--compressed', '--max-time', '16',
           '--max-filesize', '16000000', '-A', 'RSS-Reader/1.0 (+https://github.com/StarryOre/rss-akislari)']
    if data is not None:
        cmd.extend(['-H', 'Content-Type: application/json', '-d', data])
    return subprocess.check_output(cmd + ['--', url], timeout=19, stderr=subprocess.DEVNULL)


def document(raw):
    tree = html.fromstring(raw.decode('utf8', 'replace') or '<html/>')
    for node in tree.xpath('//style|//noscript|//script[not(@type="application/ld+json")]'):
        node.drop_tree()
    return tree


def parts(node):
    return [' '.join(s.split()) for s in node.xpath('.//text()[not(ancestor::script)]') if s.strip()]


def deadline(value):
    match = re.search(r'(\d\d)[./-](\d\d)[./-](20\d\d)(?:\s+(?:saat\s*)?(\d\d)[:.](\d\d))?', value)
    if match:
        d, m, y, hour, minute = match.groups()
        try:
            return datetime(int(y), int(m), int(d), int(hour or 23), int(minute or 59), tzinfo=ZONE)
        except ValueError:
            return None


@dataclass
class Post:
    url: str
    title: str
    info: str
    category: str
    when: datetime = NOW
    priority: int = 0


def clean(s):
    return re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]', '', s).strip()


def write_feed(filename, title, home, description, posts, failed=(), stale_hours=48):
    """Retain a matching source only on a read failure, never on a negative match."""
    path = Path(filename)
    previous = {}
    if path.is_file():
        for i in ET.parse(path).findall('channel/item'):
            link = i.findtext('link')
            previous[link] = i
    current = {}
    for p in posts:
        if not p or not p.url.startswith('https://'):
            continue
        if p.url in previous:
            p.when = parsedate_to_datetime(previous[p.url].findtext('pubDate'))
        current.setdefault(p.url, p)
    for url, i in previous.items():
        if url in current or not (url in failed or urlsplit(url).hostname in failed):
            continue
        info = i.findtext('description', '')
        when = parsedate_to_datetime(i.findtext('pubDate'))
        end = deadline(info) if info.startswith('Son başvuru ') else None
        if (end and end >= NOW) or (not end and NOW - when < timedelta(hours=stale_hours)):
            current[url] = Post(url, i.findtext('title'), info, i.findtext('category'), when)
    rss = ET.Element('rss', version='2.0')
    channel = ET.SubElement(rss, 'channel')
    for k, v in [('title', title), ('link', home), ('language', 'tr-TR'), ('description', description)]:
        ET.SubElement(channel, k).text = v
    for p in sorted(current.values(), key=lambda r: (-r.priority, -r.when.timestamp(), r.title)):
        i = ET.SubElement(channel, 'item')
        for k, v in [('title', p.title), ('category', p.category), ('link', p.url),
                     ('description', escape(p.info)), ('pubDate', format_datetime(p.when))]:
            ET.SubElement(i, k).text = clean(v)
        ET.SubElement(i, 'guid', isPermaLink='false').text = sha256(p.url.encode()).hexdigest()
    ET.indent(rss)
    raw = ET.tostring(rss, encoding='UTF-8', xml_declaration=True)
    assert len(ET.fromstring(raw).findall('channel/item')) == len(current)
    path.write_bytes(raw)
    print(filename, len(current), 'ilan')
