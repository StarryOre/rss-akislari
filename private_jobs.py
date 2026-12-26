"""Build the Bursa office jobs feed from public listings, with remote projects marked separately."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import json
import re
from urllib.parse import urljoin, urlsplit
from lxml import html
from job_common import NOW, READ_ERRORS, Post, deadline, document, get, parts, write_feed
from job_rules import CENTRE, OTHER, fold, good_title, private_flags

OFFICE = 'https://bursaisofisi.bursa.bel.tr/Home/ilanarama'
MIRROR = 'https://kamumemuralimi.net/il/bursa/'
KARIYER = 'https://www.kariyer.net/is-ilanlari/bursa-'
LISTS = {
    OFFICE: ('Bursa İş Ofisi', r'/Home/ilangoruntule\?pOId=\d+'),
    **{MIRROR + key + '/': ('İŞKUR ilan özeti', r'/iskur-is-ilanlari/[^/]+-\d+/')
       for key in ('insan-kaynaklari-yonetim', 'buro-idari-isler', 'muhasebe-finans')},
    **{KARIYER + key: ('Kariyer.net', r'/is-ilani/[^/]+-\d+')
       for key in ('insan+kaynaklari', 'ofis+elemani', 'operasyon', 'on+muhasebe', 'satin+alma')},
}
REMOTE = {
    'TSMG': 'https://api.lever.co/v0/postings/tsmg?mode=json&location=Remote%20in%20Turkey',
    'Welocalize': 'https://api.lever.co/v0/postings/weloglobal?mode=json'
}


def listings(page, spec):
    source, pattern = spec
    doc = document(get(page))
    found, seen = {}, False
    for a in doc.xpath('//a[@href]'):
        url = urljoin(page, a.get('href').strip()).split('#')[0]
        if not url.startswith('https://' + urlsplit(page).netloc + '/') or not re.search(pattern, url, re.I):
            continue
        seen = True
        labels = [s for s in parts(a) if fold(s) not in ('sponsorlu ilan', 'yeni', 'acil', 'one cikan ilan')]
        if not labels or not good_title(labels[0]):
            continue
        if OTHER.search(fold(labels[0])) and not CENTRE.search(fold(labels[0])):
            continue
        found[url] = source, labels
    if not seen:
        raise ValueError('No listing markup')
    return found


def field(lines, key):
    for i, s in enumerate(lines[:-1]):
        if fold(s).rstrip(':') == key:
            return lines[i + 1]
    return ''


def career_detail(doc, labels):
    for j in doc.xpath('//script[@type="application/ld+json"]/text()'):
        try:
            data = json.loads(j)
        except ValueError:
            continue
        for item in data if isinstance(data, list) else [data]:
            if not isinstance(item, dict) or item.get('@type') != 'JobPosting':
                continue
            title = item.get('title') or labels[0]
            firm = (item.get('hiringOrganization') or {}).get('name', '')
            work = ' '.join(parts(html.fromstring('<div>' + (item.get('description') or '') + '</div>')))
            work += ' ' + str(item.get('experienceRequirements') or '')
            places = item.get('jobLocation') or []
            cities = []
            for place in places if isinstance(places, list) else [places]:
                addr = place.get('address', {}) if isinstance(place, dict) else {}
                if isinstance(addr, dict):
                    cities.append(' '.join(str(addr.get(k) or '') for k in ['addressLocality', 'addressRegion']))
            location = next((x for x in cities if 'bursa' in fold(x) or CENTRE.search(fold(x))), '')
            date = str(item.get('validThrough') or '')[:10]
            end = deadline('.'.join(reversed(date.split('-'))))
            if len(work) > 70:
                return title, firm, location or ' '.join(labels[2:4]), work, end
    rows = parts(doc)
    start = next((i for i, s in enumerate(rows) if 'genel nitelikler' in fold(s) or fold(s) == 'is tanimi'), None)
    if start is None:
        raise ValueError('No job details')
    text = ' '.join(rows[start:])
    text = re.split(r'Benzer [İi]lanlar|Diğer [İi]lanlar|Firma Bilgileri|Pozisyon Bilgileri', text)[0]
    return labels[0], labels[1], ' '.join(labels[2:4]), text, None


def detail(url, source, labels):
    doc = document(get(url))
    rows = parts(doc)
    raw = ' '.join(rows)
    if re.search(r'ilan(in)? (?:yayindan kaldirildi|suresi doldu|kapandi)|basvuru suresi dolmustur', fold(raw)):
        return
    extra = []
    if source == 'Bursa İş Ofisi':
        title = ' '.join(parts(doc.xpath('//h1')[0]))
        at = rows.index(title)
        firm, city = rows[at + 1], rows[at + 3]
        work = raw.split('İş tanımı', 1)[1].split(' Firma ', 1)[0]
        end = deadline(field(rows, 'son basvuru'))
        hours = field(rows, 'mesai saatleri')
        if re.fullmatch(r'[0-9.:\s–-]{8,25}', hours):
            extra.append(hours)
    elif source == 'İŞKUR ilan özeti':
        heading = ' '.join(parts(doc.xpath('//h1')[0]))
        title, city = re.split(r'\s+İş İlanı\s+[–—-]\s+', heading, maxsplit=1)
        city, firm = city.split(',')[0], ''
        work = raw.split('İş Tanımı', 1)[1].split(' Ücret ', 1)[0]
        end = deadline(work.split('Son Başvuru Tarihi', 1)[1])
        extra.append('İŞKUR no ' + re.search(r'-(\d+)/', url)[1].zfill(11))
    else:
        title, firm, city, work, end = career_detail(doc, labels)
        if not re.search(r'\bbursa\b', fold(city)) and not CENTRE.search(fold(city)):
            return
        city = re.split(r'İş Yerinde|Hibrit|Uzaktan|Tam zamanlı|Ort\.', city)[0].strip() or 'Bursa'
    if (not end and source != 'Kariyer.net') or len(work) < 45:
        raise ValueError('Missing detail fields')
    if end and end < NOW:
        return
    flags = private_flags(title, city, work)
    if flags is None:
        return
    if not CENTRE.search(fold(city)):
        flags.append('İlçeyi kontrol et')
    if end:
        extra.insert(0, 'Son başvuru ' + end.strftime('%d.%m.%Y'))
    info = ' · '.join(extra + flags + [source])
    caption = city[:48] + ' | ' + title
    if firm:
        caption += ' — ' + firm[:85]
    rank = 2 if 'Başlangıç düzeyine açık' in flags else 1
    return Post(url, caption, info, source, priority=rank)


def remote_job(company, job):
    loc = fold(job['categories'].get('location', ''))
    title = job['text']
    body = fold(job.get('descriptionPlain', '') + ' ' + str(job.get('lists') or ''))
    if not re.search(r'\b(?:turkey|turkiye)\b', loc) or 'turkish' not in fold(title):
        return
    if 'remote' not in loc and job.get('workplaceType') != 'remote' and 'work from home' not in body:
        return
    if not re.search(r'quality|rater|verificat|validat|trainer|annotation|labeling|support', fold(title)):
        return
    if re.search(r'senior|manager|lead\b|engineer|translation|farsi|kyrgyz|uzbek', fold(title)):
        return
    link = job['hostedUrl']
    if not link.startswith('https://jobs.lever.co/'):
        return
    if re.search(r'\b(?:[2-9]|[1-9]\d)\+? years? (?:of )?(?:relevant )?experience', body):
        return
    flags = ['Türkiye’den uzaktan', 'İngilizce ve değerlendirme koşullarına bak']
    kind = fold(job['categories'].get('commitment', ''))
    if re.search(r'contract|freelance|project|task.based|talent pool|network', kind + ' ' + body + ' ' + fold(title)):
        label = 'Proje'
        flags.append('İş hacmi ve süre değişebilir')
    else:
        label = 'Uzaktan'
    if 'network' in fold(title):
        flags.append('Aday havuzu')
    if 'part' in kind:
        flags.append('Yarı zamanlı seçenek')
    return Post(link, label + ' | ' + title + ' — ' + company, ' · '.join(flags), company)


def build():
    queue, posts, failed = {}, [], set()
    sources = 0
    for page, spec in LISTS.items():
        try:
            matches = listings(page, spec)
            print('Liste', page, len(matches))
            queue.update(matches)
            sources += 1
        except READ_ERRORS as e:
            print('::warning::Liste okunamadı', page, type(e).__name__)
            failed.add(urlsplit(page).hostname)

    def safe_detail(pair):
        url, args = pair
        try:
            return detail(url, *args)
        except READ_ERRORS as e:
            return url, type(e).__name__

    issues = Counter()
    with ThreadPoolExecutor(3) as pool:
        for result in pool.map(safe_detail, queue.items()):
            if isinstance(result, tuple):
                failed.add(result[0])
                issues[(urlsplit(result[0]).hostname, result[1])] += 1
            elif result:
                posts.append(result)
    if issues:
        print('::warning::Okunamayan ayrıntılar', dict(issues))
    for name, url in REMOTE.items():
        try:
            data = json.loads(get(url))
            if not isinstance(data, list):
                raise ValueError('No jobs list')
            rows = [remote_job(name, j) for j in data]
            posts.extend(r for r in rows if r)
            sources += 1
        except READ_ERRORS as e:
            print('::warning::Uzaktan ilanlar okunamadı', name, type(e).__name__)
            failed.add('jobs.lever.co')
    if not sources or (queue and sum(issues.values()) == len(queue) and not posts):
        raise SystemExit('İlan kaynakları okunamadı. Önceki dosya korunuyor.')
    print('Kabul', dict(Counter(r.category for r in posts)))
    write_feed('ozel-sektor.xml', 'Özel sektör | Bursa ve uzaktan', OFFICE,
               'Bursa büro ve operasyon işleri, Türkiye’den uzaktan projeler. Tarih ilk görülme zamanıdır. Başvuru şartlarını kaynaktan doğrulayın.',
               posts, failed)


if __name__ == '__main__':
    build()
