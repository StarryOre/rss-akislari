"""Select local service news and match related headlines without changing RSS IDs."""
import re
import unicodedata
from datetime import timedelta
from email.utils import parsedate_to_datetime


def normalize(text):
    text = text.split(' — ', 1)[-1].lower().replace('ı', 'i')
    text = re.sub(r'[’‘“”…–—]', ' ', text)
    text = unicodedata.normalize('NFKD', text).encode('ascii', 'ignore').decode()
    return ' '.join(re.findall(r'[a-z0-9]+', text))


def relevant(t):
    def has(expr):
        return re.search(r'\b(?:' + expr + ')', t) is not None

    utility = has(r'su\b|suyu\b|elektrik|dogal ?gaz|buski|uedas|bursagaz|internet')
    if utility and has(r'kesinti(?!siz)|kesil|verileme|olmayacak|ariza|susuz|elektriksiz|patlak|patladi|zehir|icmeyin|kisitlama'):
        return True
    if has(r'trafige kapa|trafige ac|ulasima kapa|ulasima ac|ulasim dur|yol\w* kapa|yol\w* acil|yol\w* ulasima|trafik\w* kilit|gecis\w* yasak|ulasim\w* aksa|alternatif guzergah'):
        return True
    if has(r'okul\w* tatil (?:mi|olacak mi)'):
        return False
    if has(r'egitime ara|okul\w* tatil|tatil edildi|tahliye edil|sokaga cikma|ormana giris|ormanlara giris|yuzme yasagi|karantina'):
        return True
    if has(r'egitim kopru|akademisyen alin|is guvenligi|yeni yil hazir|yogun ilgi|kac tane|personel alin'):
        return False
    if has(r'deprem mi oldu|son depremler|tatil mi|tatil olacak mi|tatbikat|radar ve eds|nobetci eczane|tarihte bugun|namaz vak|spor kulub|bursaspor|magazin|trafikten men'):
        return False
    if has(r'deprem|sarsinti') and has(r'buyuklug|sallandi|sarsildi|hissedildi|meydana geldi|afet|haberlesme|riskli bina|yikim'):
        return True
    if has(r'orman yangin|deprem oldu|yollar buz|egitim ogretime ara|okullar kapat|su baskini uyari'):
        return True
    if has(r'sari kod|turuncu kod|kirmizi kod|alarm seviyesi|olaganustu hal|afet bolgesi'):
        return True
    if has(r'firtina|lodos|kuvvetli|siddetli|saganak|don\b|buzlanma|sel\b|taskin|hortum|tipi\b|dolu\b|kar yagis|cig\b|yangin|heyelan|hava kirliligi|salgin|karbonmonoksit|asiri sicak|zehirlenme') and has(r'uyar|alarm|tehlike|bekleniyor|risk|tahliye|kontrol altina alinam|yayiliyor|yasak|bosaltil'):
        return True
    if has(r'kaza|carpti|carpis|devrildi|yaralandi|kavga|cinayet|gozalti|tutuk|operasyon|hirsiz|dolandir|satilik|konkordato|iflas|kutlama|toren|bir araya geldi'):
        return False
    if has(r'budo\b|ido\b|burulas|bursaray|bursakart|teleferik|tramvay|metro\b|metroy|rayli sistem|otobus|minibus|dolmus|taksi\b|toplu tasima|toplu ulasim|feribot|vapur|deniz otobus|hizli tren|havaalani|havalimani|ucus|otopark|bisiklet yolu|ulasim|ukome'):
        return has(r'sefer|hat\b|hatt|hatlar|guzergah|saat|durak|istasyon|ucret|tarife|fiyat|zam\b|ucretsiz|indirim|iptal|ertelen|degis|yeni\b|donem|duyur|bakim|onarim|calisma|insaat|uzati|proje|ihale|karar|acil|kapa|aktarma|ariza|durdu|basla|engeli|uyari|eklen|ring\b')
    if has(r'yol\b|yolu|otoyol|otoban|kopru|tunel|kavsak|bulvar|cadde|alt gecit|ust gecit|trafik|cevre yol'):
        return has(r'calisma|genislet|duzenle|acili|acild|acilac|kisit|yonlend|alternatif|guzergah|ihale|bakim|onarim|insa|proje|tek yon|serit|kapat|ulasim|trafik akis|gecis ucret')
    if has(r'baraj|icme suyu|buski|su tarif|su fiyat|su ucret|suya zam|ekmege zam|ekmek fiyat|besas|dogal ?gaz|elektrik tarif|cop vergisi|emlak vergisi'):
        return has(r'doluluk|kuraklik|su kaldi|tuken|uyari|kriz|kisit|tasarruf|zam\b|ucret|tarife|indirim|fiyat|degis|yatirim|hat\b|hatt|kavustu')
    if has(r'imar plani|imar degisik|imar duzen|imar mesaisi|kentsel donusum|kamulastir|riskli alan|rezerv alan|acele kamulastirma|askiya cik|imar izin'):
        return not has(r'egitim|seminer|konferans|panel\b')
    if has(r'belediye meclis|buyuksehir meclis|belediyesi meclis|valilik|valiligi|buyuksehir belediye|il hifzissihha'):
        return has(r'karar|yasak|yeni uygulama|tedbir|onay|yururlu|butce|duzenleme|kisitla|afet|acil durum')
    if has(r'hastane') and not has(r'hizmet|yogun bakim|yeni hastane|yatirim|acil|tasin|kapa|randevu|yeni bina|poliklinik|tedavi'):
        return False
    if has(r'altyapi|kanalizasyon|isale hatti|yagmur suyu|hastane|yogun bakim|saglik ocagi|aile sagligi|huzurevi|kres\b|ogrenci yurdu|sosyal konut|sosyal yardim|belediye tesisi|yeni tesis|iskele|sehir meydani'):
        return has(r'yeni\b|yapil|kurul|basla|yatirim|hizmete|kapa|acil|ihale|onay|proje|guclu altyapi|altyapi hamle|bakim|onarim|basvuru')
    return False


DISTRICTS = set('osmangazi yildirim nilufer mudanya gemlik iznik inegol orhangazi orhaneli mustafakemalpasa karacabey yenisehir kestel gursu buyukorhan harmancik keles'.split())
IGNORE = set('bursa bursada da de den dan nin nun in un na ne ya ye ve bu bir ile icin son iste yeni geldi dikkat aciklandi belli oldu duyurdu kritik onemli buyuksehir belediyesi dakika haber tarih saat verdi'.split())
MONTH = r'ocak|subat|mart|nisan|mayis|haziran|temmuz|agustos|eylul|ekim|kasim|aralik'


def signature(t, when):
    words = set(t.split())
    dates = set(re.findall(r'\b\d{1,2} (?:' + MONTH + r')\b', t))
    routes = set(re.findall(r'\b(?:[a-z]{1,3}\d{1,3}[a-z]?|\d{1,3} [a-z]\d?)\b', t))
    numbers = set(re.findall(r'\b\d+\b', t))
    return t, when, words - IGNORE, words & DISTRICTS, dates, routes, numbers


def same_story(a, b):
    t, when, words, places, dates, routes, nums = a
    u, other, more, areas, days, lines, values = b
    if abs(when - other) > timedelta(hours=30):
        return False
    if t == u:
        return True
    if (places and areas and places != areas) or (dates and days and dates != days) or routes != lines:
        return False
    if nums and values and nums.isdisjoint(values):
        return False
    if any((x in t) != (x in u) for x in ('su kesinti', 'elektrik kesinti', 'dogalgaz kesinti')):
        return False
    if 'kesinti' in t and 'kesinti' in u:
        for pattern in (r'\b\w+ mahalle', r'\b\d+ saat', r'\b\d+ ilce'):
            first, second = re.search(pattern, t), re.search(pattern, u)
            if first and second and first[0] != second[0]:
                return False
    if any((x in t) != (x in u) for x in ('yeniden basla', 'yeniden acil', 'normale don', 'sona erdi', 'giderildi')):
        return False
    overlap = len(words & more)
    if 'imar plani' in t and 'imar plani' in u:
        prefix = r'\b\d+ bolgede imar plani degisti\b'
        left, right = re.search(prefix, t), re.search(prefix, u)
        if left and right and left[0] == right[0]:
            return True
    if words == more and overlap >= 2:
        return True
    if min(len(t), len(u)) >= 28 and (t.startswith(u + ' ') or u.startswith(t + ' ')):
        return True
    if overlap >= 4 and (overlap >= .72 * min(len(words), len(more)) or overlap >= .55 * len(words | more)):
        return True
    if 'otobus' in t and 'otobus' in u and nums & values and abs(when - other) < timedelta(hours=2):
        if all('hat' in s and ('guzergah' in s or 'yol calisma' in s) for s in (t, u)):
            return True
    if dates & days and {'budo', 'ido'} & words & more and 'yolcu' in t and 'yolcu' in u:
        return all((s in t) == (s in u) for s in ('iptal', 'zam ', 'ucret', 'indirim'))
    if 'taksi' in words & more and 'yilbasi' in t and 'yilbasi' in u and 'ucret' in t and 'ucret' in u:
        return True
    return False


def select(previous, incoming):
    # Prefer a previously published GUID, then the more descriptive title in a new batch.
    kept, seen = {}, []
    def order(item):
        title = item.findtext('title').split(' — ', 1)[-1]
        return (title.endswith(('...', '…')), -len(title), item.findtext('link'))
    for batch in (previous, incoming):
        for item in sorted(batch.values(), key=order):
            link = item.findtext('link')
            if link in kept:
                continue
            t = normalize(item.findtext('title'))
            if item.findtext('title').endswith(('...', '…')) and 'bursadabugun.com/haber/' in link:
                slug = re.sub(r'-\d+\.html$', '', link.rsplit('/', 1)[-1])
                full = normalize(slug)
                if full.startswith(t):
                    t = full
            if not relevant(t):
                continue
            key = signature(t, parsedate_to_datetime(item.findtext('pubDate')))
            if any(same_story(key, old) for old in seen):
                continue
            kept[link] = item
            seen.append(key)
    return kept
