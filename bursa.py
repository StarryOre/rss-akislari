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

def save(file,title,home,items,limit):
    rss=E.Element('rss',version='2.0')
    ch=E.SubElement(rss,'channel')
    for k,v in [('title',title),('link',home),('description',title+' | Bağımsız RSS'),('language','tr-TR')]:
        E.SubElement(ch,k).text=v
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
        names={urljoin(base,a.get('href')):a.xpath('string(../../div//img/@alt)') for a in page(base+'yazarlar').xpath('//a[contains(@class,"title-3-line")]')}
        for r in rows:
            url=r.findtext('link')
            add(url,r.findtext('title'),parsedate_to_datetime(r.findtext('pubDate')),names.get(url,''))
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
                print('Article unavailable',url,str(e)[:90])
    if not rows or not items:raise ValueError('No matching entries')
    save(file,source+(' | Köşe Yazıları' if kind=='yazarlar' else ' | Bursa Haberleri'),base,items,100)
    print(file,len(items)-count,'new',flush=True)

def run(job):
    try:process(job)
    except Exception as e:
        print(job,str(e)[:220],flush=True)
        return job
if __name__=='__main__':
    jobs=[(d,k) for k in ['yazarlar','haber'] for d in sites]
    with ThreadPoolExecutor(4) as pool:
        failures=list(filter(None,pool.map(run,jobs)))
    for k,label in [('yazarlar','Köşe Yazıları'),('haber','Yerel Haberler')]:
        allitems={}
        for d in sites:
            allitems.update(read(Path(d.split('.')[0]+'-'+k+'.xml')))
        seen=set()
        for url,item in list(allitems.items()):
            key=item.findtext('title').split(' — ',1)[-1].lower().strip(' .!?')
            if k=='haber' and key in seen: del allitems[url]
            seen.add(key)
        if allitems:save(Path('bursa-'+k+'.xml'),'Bursa | '+label,'https://github.com/StarryOre/rss-akislari',allitems,300)
    if failures:sys.exit(1)
