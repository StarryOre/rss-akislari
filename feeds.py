"""Public event, recruitment and editorial RSS feeds. pubDate is first detection."""
import hashlib,html,json,re,subprocess,sys
from datetime import datetime,timedelta
from zoneinfo import ZoneInfo
from pathlib import Path
from email.utils import format_datetime,parsedate_to_datetime
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urljoin,quote
from lxml import html as H, etree as E
from bursa_dedup import load_sources, merge_bursa, put_source_row, same_listing
now=datetime.now(ZoneInfo('Europe/Istanbul')).replace(microsecond=0)
today=now.date()
months='Ocak Şubat Mart Nisan Mayıs Haziran Temmuz Ağustos Eylül Ekim Kasım Aralık'.split()
cache='--local' in sys.argv
sources={
'env7':('Kültür Envanteri','https://kulturenvanteri.com/region/bursa'),
'mer':('Merinos AKKM','https://www.merinosakkm.com/etkinlikler'),
'visit':('Visit Bursa','https://visitbursa.org.tr/tr'),
'kul':('Bursa Kültür','https://bursakultur.com/'),
'bub':('Bubilet','https://www.bubilet.com.tr/bursa'),
'bile3':('Biletinial','https://biletinial.com/tr-tr/List/GetMoreItems?cityId=11&page=1&region=tr-tr&pageSize=80'),
'bix2':('Biletix','https://www.biletix.com/anasayfa/BURSA/tr'),
'hafta':("Bursa’da Bu Hafta",'https://www.bursadabuhafta.com/'),
'kam':('Kamu İlan','https://kamuilan.sbb.gov.tr/'),
'isk6':('İŞKUR Bursa','https://www.iskur.gov.tr/ilanlar/kurumdisi-kamu-isci-alim-ilanlari/?idId=bursa&il=Bursa'),
'isk7':('İŞKUR Bursa','https://www.iskur.gov.tr/ilanlar/kamu-memur-alim-ilanlari/?idId=bursa&il=Bursa'),
'yer2':('Yerel Yönetimler','https://yerelyonetimler.csb.gov.tr/duyurular'),
'kar':('Kariyer Kapısı','https://kariyerkapisi.gov.tr/RSS'),
'res':('Resmî Gazete','https://www.resmigazete.gov.tr/'),
'nuka':('Nuka Knights','https://nukaknights.com/en/'),
'run2':('RunRepeat','https://runrepeat.com/'),
'kaan':("Kaan’ın Tavsiyesi",'https://www.kaanintavsiyesi.com/')}
groups={'bursa-kultur':('Kültür Envanteri | Bursa','env7'),'bursa-etkinlik':('Bursa | Etkinlikler','mer visit bub bile3 bix2 kul hafta'),
'kamu':('Kamu | Personel Alımları','isk7 isk6 kam res yer2 kar'),
'nuka':('Nuka Knights | Fallout 76','nuka'),'runrepeat':('RunRepeat | Shoe Reviews','run2'),
'kaan':("Kaan’ın Tavsiyesi | Filmler",'kaan')}
def clean(s):return ' '.join(str(s or '').split())
def parts(a):return [clean(t) for t in a.itertext() if clean(t)]
def get(url):
 return subprocess.check_output(['curl','--compressed','-fsSL','--proto','=https','--max-time','24','--max-filesize','15000000','-H','Accept: application/pdf' if url.endswith('.pdf') else 'Accept: text/html,application/xhtml+xml,application/json;q=0.9,*/*;q=0.8','-A','RSS-Reader/1.0 (+https://github.com/StarryOre/rss-akislari)',url],timeout=30)
def calendar(s):
 m=re.search(r'(\d{1,2})\s+([A-Za-zÇŞİÖÜĞçşığüö]+)(?:\s+(20\d\d))?',s)
 if not m:return
 month=next((j for j,x in enumerate(months,1) if x.startswith(m[2])),None)
 if not month:return
 return datetime(int(m[3] or today.year+(month<today.month-5)),month,int(m[1])).date()
def numeric(t):return datetime.strptime(t[:10],'%d.%m.%Y').date()
def pdf_jobs(base):
 u=urljoin(base,now.strftime('ilanlar/eskiilanlar/%Y/%m/%Y%m%d-4.htm'))
 doc=H.fromstring(get(u).decode('cp1254','replace'))
 def extract(a):
  if not re.fullmatch(r'\d{8}-4-\d+\.pdf',a.get('href','')):return
  url=urljoin(u,a.get('href'))
  try:
   txt=subprocess.run(['pdftotext','-f','1','-l','1','-','-'],input=get(url),stdout=subprocess.PIPE,timeout=10,check=True).stdout.decode('utf8','replace')
   heading=clean(txt[:700]).replace('İ','i').lower()
   if re.search(r'personel al|işçi al|memur al|eleman al|öğretim (?:üyesi|elemanı) al|giriş sınavı|uzman yardımcılığı|araştırma görevlisi al|akademik personel|sözleşmeli personel|kadro.*alınacaktır',heading):
    return url,clean(a.text_content()).rstrip(':'),'Personel veya sınav ilanı · '+today.strftime('%d.%m.%Y')
  except Exception as e:print('PDF',type(e).__name__)
 if not doc.xpath('//a[@href]'):raise ValueError('No PDF links')
 with ThreadPoolExecutor(3) as pool:return list(filter(None,pool.map(extract,doc.xpath('//a[@href]'))))
def fetch(k):
 site,base=sources[k]
 rows={}
 def put(url,title,info='',end=None,key=None):
  if end and end<today:return
  link=quote(urljoin(base,url),safe=":/?&=%-._~+")
  if not link.startswith('https://') or not clean(title):return
  guid=hashlib.sha256((site+'|'+(key or link)).encode()).hexdigest()
  row=(link,clean(title),clean(info),site)
  if k in groups['bursa-etkinlik'][1].split():
   put_source_row(rows,guid,row)
  else:rows.setdefault(guid,row)
 if k=='res':
  if cache:return {}
  for a in pdf_jobs(base):put(*a)
  return rows
 raw=Path(k).read_bytes() if cache else get(base)
 s=raw.decode('utf8','replace')
 if k=='kar':
  root=E.fromstring(raw,E.XMLParser(resolve_entities=False,no_network=True))
  if root.tag!='rss':raise ValueError('Kariyer Kapısı RSS alınamadı')
  for item in root.findall('channel/item'):
   url=item.findtext('link','').strip()
   if not url.startswith('https://kariyerkapisi.gov.tr/IlanDetay?i='):continue
   desc=clean(item.findtext('category'))
   try:desc+=' · Yayın '+parsedate_to_datetime(item.findtext('pubDate')).strftime('%d.%m.%Y')
   except (ValueError,TypeError):pass
   put(url,item.findtext('title'),desc)
  if not rows:raise ValueError('Kariyer Kapısı bağlantısı bulunamadı')
  return rows
 if k=='bile3':
  for r in json.loads(s)['items']:
   if r['cityName']!='Bursa' or not r['seoUrl']:continue
   path='/tr-tr/'+r['organizerUrl']+'/'+r['seoUrl']
   venue=r['saloonName'] or 'Mekân belirtilmedi'
   put(path,r['name'],' · '.join(filter(None,[r['dateText'],venue,r['categoryName']])))
  return rows
 d=H.fromstring(s)
 if k=='env7':
  for a in d.xpath('//a[starts-with(@href,"/asset/")]'):
   p=parts(a)
   if len(p)>1:put(a.get('href'),p[1],' · '.join(p[2:]))
 elif k=='mer':
  for a in d.xpath('//a[contains(@href,"/etkinlik-detay/")]'):
   p=parts(a)
   if len(p)>=2:put(a.get('href'),p[0],' · '.join(p[1:]),numeric(p[-1]))
 elif k=='visit':
  for a in d.xpath('//a[contains(@href,"bursa.bel.tr/etkinlik/")]'):
   p=parts(a)
   if len(p)>=5:put(a.get('href'),p[-3],p[-2]+' · '+p[-1],calendar(p[-2].split('–')[-1]))
 elif k=='kul':
  for a in d.xpath('//a[contains(@href,"/haber-detay/") and contains(@class,"card-title")]'):
   p=parts(a.getparent())
   if calendar(p[-1]) and calendar(p[-1])>=today-timedelta(days=31) and re.search('festival|konser|sergi|tiyatro|kültür sanat|etkinlik|atölye|söyleşi',p[0],re.I):
    put(a.get('href'),p[0],'Kültür duyurusu · '+p[-1])
 elif k=='bub':
  for a in d.xpath('//a[starts-with(@href,"/bursa/etkinlik/") and @title]'):
   p=parts(a)
   if len(p)>=3 and calendar(p[2]):put(a.get('href'),p[0],p[2]+' · '+p[1],calendar(p[2]))
 elif k=='bix2':
  for match in re.finditer(r'"event":(\{[^{}]*"venueCity":"Bursa"[^{}]*\})',s):
   r=json.loads(match[1])
   if r.get('eventCode') and r.get('firstPerformanceDate'):
    start=datetime.fromtimestamp(r['firstPerformanceDate']/1000,now.tzinfo)
    end=datetime.fromtimestamp((r.get('lastPerformanceDate') or r['firstPerformanceDate'])/1000,now.tzinfo)
    schedule=start.strftime('%d.%m.%Y %H:%M')
    if start!=end:schedule+=' – '+end.strftime('%d.%m.%Y %H:%M')
    put('/etkinlik/'+r['eventCode']+'/TURKIYE/tr',r['eventName'],schedule+' · '+str(r.get('venueName','')),end.date())
 elif k=='kam':
  for a in d.xpath('//a[starts-with(@href,"ilanDetay.aspx")]'):
   p=parts(a)
   if len(p)<3:continue
   span=p[-1].strip('() ')
   if '-' not in span:continue
   put(a.get('href'),' '.join(p[:-1]),span,calendar(span.split('-')[-1]),' '.join(p[:-1])+span+str(today.year))
 elif k.startswith('isk'):
  for tr in d.xpath('//tr[@data-file-url]'):
   p=parts(tr)
   if len(p)>=2:put(tr.get('data-file-url'),clean(tr.find('td[2]').text_content()),'Son tarih · '+p[0],numeric(p[0]))
 elif k=='run2':
  for a in d.xpath('//a[contains(@class,"rr-slider-slide") and preceding::h2[1][contains(.,"Latest reviews")]]'):
   p=parts(a)
   if len(p)==2 and re.fullmatch(r'\w+ \d+, 20\d\d',p[1]):put(a.get('href'),p[0],p[1])
 elif k=='nuka':
  for a in d.xpath('//a[starts-with(@href,"/articles/") and @title and not(@class)]'):
   put(a.get('href'),a.get('title'))
 elif k=='kaan':
  for a in d.xpath('//a[contains(@href,"/film/")]'):
   p=parts(a)
   if a.get('class')=='yazi-':put(a.get('href'),' '.join(p[:2]),p[2])
   elif 'genel-sira' in a.get('class',''):
    y=next((i for i,t in enumerate(p) if re.fullmatch(r'\(\d{4}\)',t)),0)
    if y>=3:put(a.get('href'),' '.join(p[y-1:y+1]),p[y-3])
 elif k in ('yer2','hafta'):
  for a in d.xpath('//a[@href]'):
   title=clean(a.text_content())
   if k=='hafta' and '/etkinlik/' in a.get('href') and len(title)>7:put(a.get('href'),title)
   elif k!='hafta' and re.search('personel al|memur al|zabıta memuru al|itfaiye eri al|sözleşmeli personel',title,re.I) and len(title)>30 and a.get('href')!='#':put(a.get('href'),title)
 if not rows and k not in ('isk6','isk7','bix2','kul'):raise ValueError('No matching entries')
 return rows
def collect(k):
 try:
  result=fetch(k)
  print(k,len(result),flush=True)
  return k,result
 except Exception as e:
  print('Unavailable',k,str(e)[:155],flush=True)
  return k,None
def publish(slug,title,keys,data):
 file=Path(slug+'.xml')
 old={n.findtext('guid'):n for n in E.parse(str(file)).findall('channel/item')} if file.exists() else {}
 bursa=slug=='bursa-etkinlik'
 if bursa:previous,old,history=load_sources(old)
 else:history=old
 current={}
 rss=E.Element('rss',version='2.0')
 ch=E.SubElement(rss,'channel')
 for tag,value in [('title',title),('link',sources[keys[0]][1]),('language','en' if slug in ['runrepeat','nuka'] else 'tr-TR'),('description',title+' | Bağımsız RSS. Tarih, ilk tespit zamanıdır.')]:
  E.SubElement(ch,tag).text=value
 for k in keys:
  records=data[k]
  if records is None:continue
  for guid,(link,name,info,site) in records.items():
   if guid in current:continue
   prev=history.get(guid)
   item=E.Element('item')
   E.SubElement(item,'title').text=(site+' — ' if len(keys)>1 else '')+name
   E.SubElement(item,'link').text=link
   E.SubElement(item,'guid',isPermaLink='false').text=guid
   E.SubElement(item,'pubDate').text=format_datetime(now)
   E.SubElement(item,'category').text=site
   E.SubElement(item,'description').text=html.escape(info or site)
   # Resolve year-less dates against this run before restoring first detection.
   if prev is not None and (not bursa or same_listing(item,prev)):
    item.find('pubDate').text=prev.findtext('pubDate')
   current[guid]=item
 for guid,item in old.items():
  site=item.findtext('category')
  if site in ('Kamu İlan','Bubilet'):
   line=html.unescape(item.findtext('description','')).split(' · ')[0].split('-')[-1]
   expiry=calendar(line)
   if expiry and (expiry<today or (expiry-today).days>180):continue
  if slug not in ['bursa-etkinlik','kamu'] or any(data[k] is None and sources[k][0]==site for k in keys) or (site=='Resmî Gazete' and now-parsedate_to_datetime(item.findtext('pubDate'))<timedelta(days=14)):
   current.setdefault(guid,item)
 if bursa:current=merge_bursa(current,previous)
 if not current:raise ValueError(slug)
 ch.extend(sorted(current.values(),key=lambda i:parsedate_to_datetime(i.findtext('pubDate')),reverse=True)[:400])
 raw=E.tostring(rss,encoding='UTF-8',xml_declaration=True,pretty_print=True)
 E.fromstring(raw)
 file.write_bytes(raw)
 print(file,len(ch.findall('item')))

def check_calendar_sources():
 candidates={
  'bbb':'https://www.bursa.bel.tr/etkinlik/takvim.ics',
  'city':'https://www.bursa.bel.tr/etkinlik',
  'nil':'https://www.nilufer.bel.tr/etkinlikler',
  'yil':'https://www.yildirim.bel.tr/etkinlikler.html',
  'osm':'https://www.osmangazi.bel.tr/etkinlikler',
  'biletino':'https://biletino.com/tr/city/bursa/',
  'takvim':'https://bilettakvimi.com/takvim/bursa/ay/'+months[today.month-1].lower().replace('ı','i')+'-'+str(today.year),
  'visit':sources['visit'][1],
  'bile':sources['bile3'][1].replace('page=1','page=2'),
 }
 def sample(pair):
  key,url=pair
  try:
   raw=subprocess.check_output(['curl','--compressed','--proto','=https','-fsSL','--max-time','9','--max-filesize','4000000','-A','RSS-Reader/1.0 (+https://github.com/StarryOre/rss-akislari)',url],timeout=11).decode('utf8','replace')
   if key=='bbb':
    return (key,len(raw),raw.count('BEGIN:VEVENT'),[x[:160] for x in raw.splitlines() if x.startswith(('SUMMARY','DTSTART','DTEND','URL','LOCATION','UID'))][:24])
   if key=='bile':
    obj=json.loads(raw)
    return (key,list(obj),len(obj['items']),[r['name'] for r in obj['items'][:4]],list(obj['items'][0]) if obj['items'] else [])
   doc=H.fromstring(raw)
   links=[a for a in doc.xpath('//a[@href]') if re.search(r'/etkinlik/|/tr/e-|/konser/|/event/|/bilet/|/tiyatro/',a.get('href')) and parts(a)]
   sample_links=[]
   for a in sorted(links,key=lambda a:-len(parts(a)))[:3]:
    sample_links.append((a.get('href')[:140],a.get('class','')[:80],parts(a)[:14],parts(a.getparent())[:12]))
   return (key,len(raw),len(links),sample_links,[a.get('href')[:110] for a in doc.xpath('//a[@href]') if len(clean(a.text_content()))>30][:10], [clean(s.text)[:470] for s in doc.xpath('//script[@type="application/ld+json"]')][:2])
  except Exception as e:return (key,type(e).__name__,getattr(e,'returncode',''))
 with ThreadPoolExecutor(4) as pool:
  for result in pool.map(sample,candidates.items()):
   print('Calendar check',json.dumps(result,ensure_ascii=False)[:3200],flush=True)

if __name__=='__main__':
 with ThreadPoolExecutor(6) as pool:data=dict(pool.map(collect,sources))
 import os
 if os.getenv("GITHUB_STEP_SUMMARY"):
  with open(os.environ["GITHUB_STEP_SUMMARY"],"a",encoding="utf8") as report:
   print("## Kaynak kontrolü\n\n| Kaynak | Bu taramada okunan kayıt |\n|---|---:|",file=report)
   for code,result in data.items():
    label=sources[code][0]
    if code in ('isk6','isk7'):label+=(' işçi' if code=='isk6' else ' memur')
    print('|',label,'|',len(result) if result is not None else 'Okunamadı','|',file=report)
    if result is None: print('::warning::'+label+' bu çalıştırmada okunamadı')
 failed=[]
 for slug,(title,keys) in groups.items():
  try:publish(slug,title,keys.split(),data)
  except Exception as e:failed.append((slug,str(e)))
 if failed:sys.exit(str(failed))

 # Optional, read-only comparison after normal production publishing.
 if os.environ.get('GITHUB_EVENT_NAME')=='push':
  try:check_calendar_sources()
  except Exception as exc:print('Calendar check unavailable',type(exc).__name__)
