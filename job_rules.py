"""Pre-screening only. Match individual qualifications and avoid combining unrelated rows."""
import re
import unicodedata


def fold(s):
    s = unicodedata.normalize('NFKD', s.lower().replace('ı', 'i').replace('–', '-').replace('’', "'"))
    return ' '.join(s.encode('ascii', 'ignore').decode().split())


EDU = re.compile(r'\b(?:calisma ekonomisi|ceko|4429|4001|herhangi bir lisans|lisans (?:duzeyinde )?(?:egitim veren )?(?:program|bolum|fakulte)\w* herhangi birinden|(?:dort|4) yillik (?:herhangi bir )?(?:lisans|yuksekogretim) (?:program|kurum)\w* mezun)\b')
P3 = re.compile(r'\b(?:kpss\s*[-/]?\s*)?p\s*0?3\b')
LICENSE = re.compile(r'(?:[a-e]\d?\)?\s*[-,]?\s*sinifi\s+(?:surucu belgesi|ehliyet)|aktif (?:arac|otomobil) kullan|ehliyet(?:li| sahibi| sart))')
HIGH = re.compile(r'\b(?:en az|asgari|taban puan\w*)\s*[:=]?\s*(?:yetmis|seksen|doksan|[789]\d|100)\b|\b(?:[789]\d|100)\s*(?:\(\w+\)\s*)?puan|\b(?:kpss\s*)?p\s*0?3\s*[:|/-]?\s*(?:[789]\d|100)\b')
LOW = re.compile(r'\b(?:en az|asgari|taban puan\w*)\s*[:=]?\s*(?:altmis|elli|[56]\d)\b|\b(?:[56]\d)\s*(?:\(\w+\)\s*)?puan|\b(?:kpss\s*)?p\s*0?3\s*[:|/-]?\s*[56]\d\b')


def evaluate(text):
    s = fold(text)
    if re.search(r'202[0-5] .{0,26}kpss', s) and not re.search(r'202[6-9] .{0,26}kpss', s):
        return
    if not P3.search(s) or not EDU.search(s):
        return
    if re.search(r'(?:ogretim (?:uyesi|elemani)|arastirma gorevlisi|mufettis yardimciligi|uzman yardimciligi)', s[:250]):
        return
    general = re.search(r'(?<!on )\blisans mezunlari icin\b.{0,65}?(?:kpss\s*)?p\s*0?3\b.{0,50}', s)
    if HIGH.search(s) and not LOW.search(s):
        return
    for match in EDU.finditer(s):
        row = s[max(0,match.start()-90):match.end()+235]
        if LICENSE.search(row) or HIGH.search(row) or re.search(r'\bp9[34]\b', row):
            continue
        if not P3.search(row):
            if not general or HIGH.search(general[0]):
                continue
            row += ' ' + general[0]
        if HIGH.search(s) and not LOW.search(row):
            continue
        category = 'Bölüm' if match[0] in ('calisma ekonomisi','ceko','4429') else 'Genel lisans'
        return category + (' · koşulları kontrol et' if LOW.search(row) or (LOW.search(s) and not HIGH.search(s)) else ' · puan şartını kontrol et')


CENTRE = re.compile(r'\b(?:yildirim|osmangazi|nilufer|kestel|gursu)\b')
OTHER = re.compile(r'\b(?:inegol|karacabey|orhangazi|yenisehir|iznik|gemlik|mudanya|mustafakemalpasa|orhaneli|buyukorhan|harmancik|keles)\b')
ROLE = re.compile(
    r'\b(?:insan kaynaklari|ik\b|hr\b|ozluk|personel (?:takip|isleri)|bordro|puantaj|ise alim|endustri iliskileri|'
    r'buro|ofis|veri (?:giris|hazirlama|kontrol)|dokumantasyon|arsiv|evrak|sekreter|yonetici asistan|'
    r'idari isler|on ?muhasebe|muhasebe (?:eleman|asistan|yardim|personel|destek)|finans (?:eleman|asistan|destek)|'
    r'operasyon|satin ?alma|lojistik|siparis|planlama|raporlama|e-?ticaret|dis ticaret|ithalat|ihracat|'
    r'satis destek|musteri (?:destek|hizmet|iliski)|yazili destek|back ?office|banka (?:gise|operasyon)|'
    r'hasta kabul|danisma gorevlisi|mezun program|management trainee|yetistirilmek uzere memur)'
)
SKIP_TITLE = re.compile(
    r'\b(?:staj|intern\b|part.time ogrenci|ogrenci|cirak|mudur|direktor|sefi|yoneticisi|amir|kidemli|senior|'
    r'muhendis|sofor|surucu|kurye|guvenlik|temizlik|cayci|cay servis|ikram|depo eleman|saha satis|pazarlama|'
    r'forklift|engelli|eski hukumlu|smart start|usta\b|mali musavir|makine operator)'
)
EXPERIENCE = re.compile(
    r'(?:en az |minimum |min[. ]*|asgari )?([1-9]\d?)(?:\s*[-/]\s*\d+)?\+?\s*(?:yil|sene|year)'
    r'(?:lik|s)?\b.{0,38}?(?:deneyim|tecrub|calismis|gorev (?:al|yap)|experience)|'
    r'(?:tecrube|deneyim|experience)\s*[: ]\s*(?:en az )?([1-9]\d?)(?:\s*[-/]\s*\d+)?\+?\s*(?:yil|sene|year)'
)
SHIFT = re.compile(r'\b(?:vardiya(?!siz)|donusumlu mesai|gece (?:mesai|calis)|nobet usulu|7/24)')
DRIVING = re.compile(r'\b(?:aktif (?:olarak )?(?:arac|otomobil|araba) kullan|(?:b|c|d|e)\s*(?:sinifi|sinif)\s*(?:ehliyet|surucu)|ehliyet (?:sahibi|sart)|ehliyetli|surucu belgesine sahip)')
BEGINNER = re.compile(r'yetistiril|deneyim(?:siz| aranm| gerekm)|tecrube(?:siz| aranm| gerekm)|yeni mezun|0\s*[-/]\s*[12]\s*yil')


def good_title(title):
    t = fold(title)
    return ROLE.search(t) and not SKIP_TITLE.search(t)


def private_flags(title, city, details):
    """None excludes an ad. Unknown requirements are not inferred from a missing field."""
    loc, s = fold(city), fold(details)
    if not good_title(title) or (OTHER.search(loc) and not CENTRE.search(loc)):
        return
    if 'ilce geneli' in s or re.search(r'ogrenci(?:si)? (?:olmak|olan)|ogrenim[ei]ne devam|universite (?:3|4)\. sinif|sadece (?:kadin|erkek) engelli', s):
        return
    if DRIVING.search(s) or LICENSE.search(s):
        return
    if SHIFT.search(re.sub(r'vardiya(?:li calisma)? (?:yok|bulunma)', '', s)):
        return
    if re.search(r'\b(?:soguk arama|tele satis|telesatis|saha satis|temizlik ve cay|cay (?:ve |ile )?temizlik)', s):
        return
    if re.search(r'(?:ileri (?:duzey|seviye)\w*|c1|c2) (?:ingilizce|almanca)|akici (?:bir sekilde )?ingilizce (?:konus|bilen)', s):
        return
    flags = []
    for m in EXPERIENCE.finditer(s):
        if re.search(r'0\s*[-/]\s*$', s[max(0, m.start()-5):m.start()]):
            continue
        if int(m[1] or m[2]) >= 2:
            return
        flags = ['1 yıl deneyim ifadesini kontrol et']
    if BEGINNER.search(s):
        flags.append('Başlangıç düzeyine açık')
    elif not flags:
        flags.append('Deneyim koşulunu kontrol et')
    if re.search(r'ikamet|civarinda yasa|servis guzergah', s):
        flags.append('İkamet veya servis koşuluna bak')
    if re.search(r'(?:ileri|iyi).{0,24}excel|excel.{0,20}ileri|pivot|vlookup|dusy?eyara', s):
        flags.append('Excel düzeyine bak')
    if re.search(r'\b(?:logo|mikro|sap|netsis|luca|eta|zirve)\b', s):
        flags.append('Program bilgisi istenebilir')
    if 'ingilizce' in s:
        flags.append('İngilizce şartına bak')
    if re.search(r'yas (?:araligi|siniri)|yaslari arasinda|yasini (?:as|doldur)', s):
        flags.append('Yaş koşuluna bak')
    return flags
