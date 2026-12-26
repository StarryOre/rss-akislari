"""Read-only smoke test for public listing pages. Never contacts applicants."""
from concurrent.futures import ThreadPoolExecutor
import re, subprocess, json
from lxml import html

PAGES = {
 'office': ('https://bursaisofisi.bursa.bel.tr/Home/ilanarama',r'ilangoruntule'),
 'office_detail': ('https://bursaisofisi.bursa.bel.tr/Home/ilangoruntule?pOId=11754',None),
 'ik':('https://kamumemuralimi.net/il/bursa/insan-kaynaklari-yonetim/',r'/iskur-is-ilanlari/.+'),
 'buro':('https://kamumemuralimi.net/il/bursa/buro-idari-isler/',r'/iskur-is-ilanlari/.+'),
 'accounting':('https://kamumemuralimi.net/il/bursa/muhasebe-finans/',r'/iskur-is-ilanlari/.+'),
 'ik_detail':('https://kamumemuralimi.net/iskur-is-ilanlari/insan-kaynaklari-yonetimi-meslek-elemani-nilufer-9948920/',None),
 'isegel':('https://isegel.net/is-ilanlari/bursa',r'/ilan/'),
 'eleman':('https://www.eleman.net/is-ilanlari/bursa/insan-kaynaklari',r'/is-ilani/'),
 'kariyer':('https://www.kariyer.net/is-ilanlari/bursa-insan+kaynaklari',r'/is-ilani/'),
 'yeni':('https://www.yenibiris.com/is-ilanlari/bursa%2Bofis-personeli',r'/is-ilani/'),
 'secretcv':('https://www.secretcv.com/is-ilanlari/bursa/ofis-elemani-is-ilanlari',r'-is-ilanlari-\d+'),
 'tsmg':('https://api.lever.co/v0/postings/tsmg?mode=json&location=Remote%20in%20Turkey','json'),
 'rws':('https://api.lever.co/v0/postings/rws?mode=json','json'),
 'welo':('https://api.lever.co/v0/postings/weloglobal?mode=json','json'),
 'bosch':('https://api.smartrecruiters.com/v1/companies/BoschGroup/postings?country=tr&city=Bursa&limit=100','json'),
 'osym':('https://www.osym.gov.tr/BasinDuyuru/Index',r'KPSS|kpss|Duyuru/'),
 'vakif':('https://vakifilan.aile.gov.tr/',r'ilan'),
 'memurjet':('https://www.memurjet.com/is-ilanlari',r'/is-ilanlari/.+'),
 'memurlar':('https://www.memurlar.net/ilan',r'/ilan/'),
 'bursa':('https://www.bursa.bel.tr/duyurular',r'/duyuru/'),
 'kamubursa':('https://kamumemuralimi.net/il/bursa/',r'/ilan/|/kamu-ilanlari/|/kamu-personel-alimi/'),
}
def check(pair):
    k,(url,pattern)=pair
    try:
        raw=subprocess.check_output(['curl','--compressed','--proto','=https','-fsSL','-A','RSS-Reader/1.0 (+https://github.com/StarryOre/rss-akislari)','--max-time','16','--max-filesize','14000000',url],timeout=20)
        if pattern=='json':
            data=json.loads(raw)
            records=data if isinstance(data,list) else data['content']
            relevant=[(x.get('text',x.get('name','')),x.get('categories',{}).get('location','')) for x in records if k=='bosch' or 'turk' in str(x.get('categories','')).lower() or 'turk' in x.get('text','').lower()]
            return [k,len(records),len(relevant),relevant[:10]]
        doc=html.fromstring(raw.decode('utf8','replace'))
        for node in doc.xpath('//script|//style|//noscript'): node.drop_tree()
        parts=lambda a: [' '.join(t.split())[:120] for t in a.itertext() if t.strip()]
        if pattern is None:
            headings=[(x.tag,parts(x)[:1]) for x in doc.xpath('//h1|//h2|//h3')][:14]
            return [k,headings,parts(doc)[:31]]
        rows=[a for a in doc.xpath('//a[@href]') if re.search(pattern,a.get('href'),re.I) and parts(a)]
        samples=[(a.get('href')[:150],parts(a)[:6],parts(a.getparent())[:7]) for a in rows[:2]]
        return [k,len(raw),len(rows),samples,[a.get('href')[:125] for a in doc.xpath('//a[@href]') if len(' '.join(parts(a)))>22][:5] if not rows else []]
    except Exception as exc:
        return [k,type(exc).__name__,getattr(exc,'returncode','')]
if __name__=='__main__':
    with ThreadPoolExecutor(4) as pool:
        for record in pool.map(check,PAGES.items()):
            print('READ',json.dumps(record,ensure_ascii=False)[:1500],flush=True)
