"""Independent Bursa columns and local headlines. Retain links, not article bodies."""
import html as h
import re, subprocess, time, sys, gzip
from pathlib import Path
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from email.utils import format_datetime, parsedate_to_datetime
from urllib.parse import urljoin, urlsplit
from concurrent.futures import ThreadPoolExecutor
from lxml import html, etree as E
from bursa_filter import select

# Store consecutive failures in an optional RSS extension in each combined feed.
STATUS = 'https://github.com/StarryOre/rss-akislari/ns/status'
E.register_namespace('status', STATUS)

TZ = ZoneInfo('Europe/Istanbul')
now = datetime.now(TZ)
sites = {'bursahaber.com':'Bursa Haber','sosyaltv.com.tr':'Sosyal TV',
         'bursahakimiyet.com.tr':'Bursa Hakimiyet','bursadabugun.com':'Bursada Bugün'}
local = re.compile(r'\b(?:bursa(?:spor|lı|li|ray|da|ya|dan|nın|nin)?|inegöl|iznik|osmangazi|mudanya|gemlik|orhangazi|orhaneli|karacabey|mustafakemalpaşa|gürsu|harmancık|büyükorhan|uludağ|burulaş|budo|buski|bursakart|bursaray|bursasporlu|nilüfer belediye\w*|yıldırım belediye\w*|kestel belediye\w*|yenişehir belediye\w*|keles belediye\w*)\b', re.I)
def fetch(url):
    data = subprocess.check_output(['curl','--compressed','-fsSL','--max-time','25','--retry','1',
        '-A','RSS-Reader/1.0 (+https://github.com/StarryOre/rss-akislari)',url])
    if data.startswith(b'\x1f'): data=gzip.decompress(data)
    return data

def page(url):
    return html.fromstring(fetch(url).decode('utf-8'))

def xml(url):
    return E.fromstring(fetch(url), E.XMLParser(resolve_entities=False,no_network=True))

def clean(text):
    return ' '.join(h.unescape(text or '').split())

def date(s):
    return datetime.fromisoformat(s).astimezone(TZ)

def save(file,title,home,items,limit,failures=None):
    rss=E.Element('rss',version='2.0')
    ch=E.SubElement(rss,'channel')
    for k,v in [('title',title),('link',home),('description',title+' | Bağımsız RSS'),('language','tr-TR')]:
        E.SubElement(ch,k).text=v
    for domain, count in sorted((failures or {}).items()):
        E.SubElement(ch, '{'+STATUS+'}failure', domain=domain, count=str(count))
    ordered=sorted(items.values(),key=lambda x:parsedate_to_datetime(x.findtext('pubDate')),reverse=True)
    ch.extend(ordered[:limit])
    data=E.tostring(rss,encoding='UTF-8',xml_declaration=True,pretty_print=True)
    E.fromstring(data)
    file.write_bytes(data)

def read(file):
    if not file.exists(): return {}
    return {i.findtext('link'):i for i in E.parse(str(file)).findall('channel/item')}

def process(job):
    domain,kind=job
    source=sites[domain]
    base='https://www.'+domain+'/'
    slug=domain.split('.')[0]
    file=Path(slug+'-'+kind+'.xml')
    items=read(file)
    count=len(items)
    partial=False
    def add(url,title,dt,author=''):
        if not url.startswith(base) or not title or dt>now+timedelta(minutes=10): return
        el=E.Element('item')
        label=(author or source)+' — '+clean(title)
        E.SubElement(el,'title').text=label
        E.SubElement(el,'link').text=url
        E.SubElement(el,'guid',isPermaLink='true').text=url
        E.SubElement(el,'pubDate').text=format_datetime(dt)
        E.SubElement(el,'category').text=source
        E.SubElement(el,'description').text=h.escape(source+(' · '+author if author else ' · Bursa'))
        items[url]=el
    def news(url,title,dt,category=False):
        if dt<now-timedelta(days=2):return
        if re.search(r'\b(?:dahil|dâhil|Türkiye genelinde|ülke genelinde|\d+ ilde|\d+ ili\b|\d+ il için|\d+ ildeki)\b',title,re.I):return
        if local.search(title) or (category and re.search(r'\b(?:nilüfer|yıldırım|kestel|keles|yenişehir|emir sultan|tophane|görükle|çekirge|cumalıkızık|tirilye|heykel|acemler)\b',title,re.I)):
            add(url,title,dt)
    if kind=='haber':
        if slug=='sosyaltv':
            rows=xml(base+'rss/bursa').findall('channel/item')
            for r in rows:
                news(r.findtext('link'),r.findtext('title'),parsedate_to_datetime(r.findtext('pubDate')),True)
        elif slug=='bursadabugun':
            rows=page(base+'bursa-bolge-haberleri').xpath('//a[starts-with(@data-angel,"haber|")][p]')
            for r in rows:
                if not (r.xpath('.//label[contains(@class,"bursa")]') or r.xpath('ancestor::*[@id="kategorimanset"]')):continue
                dt=datetime.fromisoformat(r.get('data-angel').split('|')[-1]).replace(tzinfo=TZ)
                news(urljoin(base,r.get('href')),clean(r.find('p').text_content()),dt,True)
        else:
            rows=xml(base+'static/sitemap/googleNews.xml').findall('{*}url')
            for r in rows:
                url=r.findtext('{*}loc')
                section=urlsplit(url).path.split('/')[1]
                if slug=='bursahakimiyet' and section not in ('bursa','bursaspor','bursa-da-spor'):continue
                news(url,r.findtext('.//{*}title'),date(r.findtext('.//{*}publication_date')),section=='bursa')
            if slug=='bursahaber':
                for r in xml(base+'rss').findall('channel/item'):
                    news(r.findtext('link'),r.findtext('title'),parsedate_to_datetime(r.findtext('pubDate')),False)
    elif slug=='sosyaltv':
        rows=xml(base+'rss/makaleler').findall('channel/item')
        try:
            names={urljoin(base,a.get('href')):a.xpath('string(../../div//img/@alt)') for a in page(base+'yazarlar').xpath('//a[contains(@class,"title-3-line")]')}
        except subprocess.SubprocessError:
            # The RSS itself is still usable when only the author directory is offline.
            names={}
            partial=True
        for r in rows:
            url=r.findtext('link')
            if not names.get(url) and url in items:
                continue
            add(url,r.findtext('title'),parsedate_to_datetime(r.findtext('pubDate')),names.get(url) or r.findtext('{*}creator',''))
    else:
        links={}
        if slug=='bursadabugun':
            for a in page(base).xpath('//a[contains(@class,"yazarKart") and span]'):
                links[urljoin(base,a.get('href'))]=(clean(a.find('span').text_content()),None)
        else:
            for month in dict.fromkeys((now.strftime('%Y-%m'),(now-timedelta(days=3)).strftime('%Y-%m'))):
                for r in xml(base+'static/sitemap/articles_'+month+'.xml').findall('{*}url'):
                    url=r.findtext('{*}loc')
                    if '/yazarlar/' in url:links[url]=('',date(r.findtext('{*}lastmod')))
            links=dict(sorted(links.items(),key=lambda x:x[1][1],reverse=True))
        rows=list(links)[:20]
        for url in rows:
            if url in items or not url.startswith(base+'yazarlar/'):continue
            name,dt=links[url]
            try:
                time.sleep(0.65)
                doc=page(url)
                title=clean(doc.xpath('string(//h1[@class="baslik" or contains(@class,"detailHeaderTitle")])'))
                if not name:
                    og=clean(doc.xpath('string(//meta[@property="og:title"]/@content)'))
                    name=og.removeprefix(title+' - ').rsplit(' - ',1)[0]
                    if name==og or len(name)>70: name=''
                if not dt:dt=date(doc.xpath('string(//meta[@name="datePublished"]/@content)'))
                if not title or not name:raise ValueError('Missing headline or author')
                add(url,title,dt,name)
            except Exception as e:
                partial=True
                print('Article unavailable',url,str(e)[:90])
    if not rows or not items:raise SourceUnavailable('No matching entries')
    save(file,source+(' | Köşe Yazıları' if kind=='yazarlar' else ' | Bursa Haberleri'),base,items,100)
    print(file,len(items)-count,'new',flush=True)

    return 'partial' if partial else 'ok'


class SourceUnavailable(Exception):
    pass


def run(job):
    try:
        return process(job)
    except (subprocess.SubprocessError, SourceUnavailable, E.XMLSyntaxError,
            E.ParserError, UnicodeDecodeError, gzip.BadGzipFile) as exc:
        print(job, str(exc)[:320], flush=True)
        return 'offline'
    except Exception:
        import traceback
        traceback.print_exc()
        return 'error'


def old_failures(path):
    if not path.exists():
        return {}
    return {e.get('domain'): int(e.get('count')) for e in
            E.parse(str(path)).findall('channel/{'+STATUS+'}failure')}


def publish(kind, label, results, known):
    path = Path('bursa-'+kind+'.xml')
    previous = read(path)
    counts = old_failures(path)
    failed = {}
    current = {}
    available = 0
    fatal = False
    for domain, source in sites.items():
        file = Path(domain.split('.')[0]+'-'+kind+'.xml')
        data = read(file)
        current.update(data)
        state = results[domain, kind]
        if state in ('ok', 'partial'):
            available += 1
        if state != 'ok':
            n = counts.get(domain, 0) + 1
            failed[domain] = n
            severe = state == 'error' or not data or n >= 3
            fatal |= severe
            level = 'error' if severe else 'warning'
            reason = 'eksik okundu' if state == 'partial' else 'okunamadı'
            print(f'::{level}::{source} / {label} {reason} ({n} tarama). Önceki kayıtlar korundu.')
    if not available or not current:
        print(f'::error::{label} için kullanılabilir kaynak yok. Son akış korundu.')
        return True
    if kind == 'haber':
        # Do not reintroduce old links from a newspaper's archive on migration.
        fresh = {url: item for url, item in current.items() if url not in known}
        current = select(previous, fresh)
        print('Yerel haberler:', len(fresh), 'aday,', len(current.keys() - previous.keys()), 'yeni')
    if not current:
        print(f'::error::{label} boş kaldı. Son akış korundu.')
        return True
    save(path, 'Bursa | '+label, 'https://github.com/StarryOre/rss-akislari', current, 300, failed)
    return fatal


def main():
    kinds = [('yazarlar','Köşe Yazıları'), ('haber','Yerel Haberler')]
    jobs = [(d, k) for k, _ in kinds for d in sites]
    known = {url for domain in sites for url in read(Path(domain.split('.')[0]+'-haber.xml'))}
    with ThreadPoolExecutor(4) as pool:
        results = dict(zip(jobs, pool.map(run, jobs)))
    errors = [publish(k, label, results, known) for k, label in kinds]
    return int(any(errors))


if __name__ == '__main__':
    sys.exit(main())
