"""Match Bursa listings across providers, keeping RSS identities and source history."""
import copy
import hashlib
import html
import json
import re
import unicodedata
from collections import Counter, defaultdict
from datetime import date
from email.utils import parsedate_to_datetime
from typing import NamedTuple

from lxml import etree as E

NS = "urn:starryore:rss:event-sources:1"
SOURCES = f"{{{NS}}}sources"
LISTING = f"{{{NS}}}listing"
HISTORY = f"{{{NS}}}retired"
FIELDS = ("title", "link", "guid", "pubDate", "category")
MERINOS = "merinos akkm"
MONTHS = "ocak subat mart nisan mayis haziran temmuz agustos eylul ekim kasim aralik".split()
MONTH_NUMBER = {s: n for n, m in enumerate(MONTHS, 1) for s in (m, m[:3])}
DAYS = "pzt sal car per cum cts paz pazartesi sali carsamba persembe cuma cumartesi pazar".split()
TIME = r"(?:[01]?\d|2[0-3]):[0-5]\d"


class Event(NamedTuple):
    name: str
    day: str
    venue: str
    times: tuple


def norm(value):
    folded = unicodedata.normalize("NFKD", value.casefold().replace("ı", "i"))
    plain = "".join(c for c in folded if not unicodedata.combining(c))
    return " ".join(re.findall(r"[^\W_]+", plain))


def parse_date(value, reference):
    """Only accept one day. Never reduce a date list or a range to its first date."""
    m = re.fullmatch(r"(\d{1,2})\.(\d{1,2})\.(20\d\d)(?:\s+(.+))?", value.strip())
    if m:
        day, month, year = map(int, m.group(1, 2, 3))
    else:
        m = re.fullmatch(r"(\d{1,2})\s+([^\W\d_]+)(?:\s+(20\d\d))?(?:\s+(.+))?", value.strip())
        if not m or norm(m[2]) not in MONTH_NUMBER:
            return None
        day, month = int(m[1]), MONTH_NUMBER[norm(m[2])]
        # Same year rollover as feeds.calendar, using the observation's local date.
        year = int(m[3] or reference.year + (month < reference.month - 5))
    rest = (m[4] or "").split()
    if rest and norm(rest[0]) in DAYS:
        rest.pop(0)
    clocks = re.split(r"\s*,\s*", " ".join(rest)) if rest else []
    if any(not re.fullmatch(TIME, clock) for clock in clocks):
        return None
    try:
        return date(year, month, day).isoformat(), tuple(sorted({t.zfill(5) for t in clocks}))
    except ValueError:
        return None


def guid(item):
    return item.findtext("guid")


def stamp(item):
    return parsedate_to_datetime(item.findtext("pubDate"))


def signature(item):
    site = item.findtext("category", "")
    name = norm(item.findtext("title", "").removeprefix(site + " — "))
    fields = html.unescape(item.findtext("description", "")).split(" · ")
    if len(fields) < 2 or not name:
        return None
    if site == "Merinos AKKM" and len(fields) == 2:
        # Official cards contain the genre and date, without the hall.
        raw_date, venue = fields[-1], MERINOS
        if name == "baba haluk bilginer":
            name = "baba"  # Observed alias. Preserve other subtitles and artist names.
    elif site == "Biletino" and item.findtext("link") == "https://biletino.com/tr/e-1erf/reckol-bursa-konseri-yas-sinirsiz-konser/":
        # Verified on this event's detail page. Other cards list only a district.
        raw_date, venue, name = fields[0], "hayal kahvesi", "reckol"
    elif site in {"Bubilet", "Biletinial", "Biletix", "Visit Bursa", "Bursa Büyükşehir", "Yıldırım Belediyesi", "Bilet Takvimi"}:
        raw_date = fields[0]
        venue = re.sub(r"^merinos (?:akk?m|ataturk kongre ve kultur merkezi)\b", MERINOS, norm(fields[1]))
        if venue in {"bursa studyou sahne", "bursa tayyare kultur merkezi", "bursa hayal kahvesi"}:
            venue = venue.removeprefix("bursa ")
        if venue == "hayal kahvesi bursa":
            venue = "hayal kahvesi"
        if venue == "studyou cafe" and name == "jam session yilbasi ozel":
            venue = "studyou sahne"
        if venue == "tayyare kultur merkezi":
            film = re.fullmatch(r"tayyare pazar sinemasi ?nda bu hafta (.+)", name)
            if film:
                name = film[1] + " tayyare pazar sinemasi"
        if venue == "swissotel uludag bursa":
            venue = "swissotel uludag"
        if venue in {"", "bursa", "merinos", "none", "mekan belirtilmedi", "tiyatro", "muzik", "sinema", "etkinlik"}:
            return None
    else:
        return None
    if name.endswith(" konseri") and len(name.split()) >= 3:
        name = name.removesuffix(" konseri")
    parsed = parse_date(raw_date, stamp(item).date())
    if parsed:
        return Event(name, parsed[0], venue, parsed[1])


def grouped(items):
    """Use the full set of candidates before filling a missing hall or time."""
    buckets, result = defaultdict(list), []
    for item in items:
        event = signature(item)
        if event is None:
            result.append([item])
        else:
            buckets[event.name, event.day].append((item, event))

    for bucket in buckets.values():
        halls = {e.venue for _, e in bucket if e.venue.startswith(MERINOS + " ")}
        by_venue = defaultdict(list)
        for item, event in bucket:
            venue = event.venue
            if venue == MERINOS:
                if item.findtext("category") != "Merinos AKKM" or len(halls) != 1:
                    result.append([item])
                    continue
                venue = next(iter(halls))
            by_venue[venue].append((item, event.times))

        for rows in by_venue.values():
            known = {t for _, t in rows if t}
            by_session = defaultdict(list)
            for item, times in rows:
                if not times and known:
                    if len(known) != 1 or len(next(iter(known))) != 1:
                        result.append([item])
                        continue
                    times = next(iter(known))
                by_session[times].append(item)
            for group in by_session.values():
                # Several cards from one provider could represent distinct sessions.
                if len({i.findtext("category") for i in group}) != len(group):
                    result.extend([i] for i in group)
                else:
                    result.append(group)
    return result


def _restore(record):
    item = E.Element("item")
    for field in FIELDS:
        E.SubElement(item, field).text = record.attrib[field]
    item.find("guid").set("isPermaLink", "false")
    E.SubElement(item, "description").text = record.text
    return item


def members(item):
    stored = item.find(SOURCES)
    return [item] if stored is None else [_restore(r) for r in stored.findall(LISTING)]


def retired(item):
    return [_restore(r) for r in item.findall(f"{SOURCES}/{HISTORY}")]


def expand_old(previous):
    """Only active listings participate in the publisher's outage and expiry rules."""
    return {guid(m): m for item in previous.values() for m in members(item)}


def load_sources(previous):
    """Migrate legacy pairs before filtering, even if one provider just dropped out."""
    if previous and not any(i.find(SOURCES) is not None for i in previous.values()):
        previous = merge_bursa(previous, previous)
    active = expand_old(previous)
    history = {guid(m): m for item in previous.values() for m in retired(item)}
    history.update(active)
    return previous, active, history


def _save(parent, tag, item):
    # No nested RSS items, even for clients that search the entire XML tree.
    attrs = {field: item.findtext(field, "") for field in FIELDS}
    E.SubElement(parent, tag, attrs).text = item.findtext("description", "")


def _compatible_sessions(a, b):
    if a.day != b.day:
        return False
    if a.venue != b.venue:
        venues = (a.venue, b.venue)
        if MERINOS not in venues or not any(v.startswith(MERINOS + " ") for v in venues):
            return False
    return a.times == b.times or len(a.times) + len(b.times) == 1


def same_listing(a, b):
    """A provider may edit a headline without creating a new performance."""
    if (a.findtext("link") == b.findtext("link")
            and a.findtext("link", "").startswith("https://www.bursa.bel.tr/etkinlik/")
            and {a.findtext("category"), b.findtext("category")} <= {"Visit Bursa", "Bursa Büyükşehir"}):
        return True
    if any(a.findtext(k) != b.findtext(k) for k in ("category", "link")):
        return False
    sa, sb = signature(a), signature(b)
    if sa and sb:
        return _compatible_sessions(sa, sb) and (sa.name == sb.name or sa[1:] == sb[1:])
    # A multi-date card can shrink as dates pass, or be renamed without any
    # change to its schedule. This exception never joins different providers.
    details = a.findtext("description", "")
    unchanged_schedule = (" · " in details and any(c.isdigit() for c in details)
                          and details == b.findtext("description"))
    return a.findtext("title") == b.findtext("title") or unchanged_schedule


def _key(group):
    events = [signature(i) for i in group]
    if not events or any(e is None for e in events):
        return None
    venue = next((e.venue for e in events if e.venue != MERINOS), MERINOS)
    times = next((e.times for e in events if e.times), ())
    return events[0]._replace(venue=venue, times=times)


def _match_previous(groups, keys, previous):
    """Assign an old RSS ID at most once, including when more sessions appear."""
    owners, by_venue = {}, defaultdict(list)
    for old_id, old in previous.items():
        listings = members(old)
        key = _key(listings)
        if key and key.venue != MERINOS:
            by_venue[key[:3]].append((old_id, key))
        for m in listings:
            owners[guid(m)] = old_id, m, key

    claims, candidates, counts = [], defaultdict(list), Counter()
    for index, group in enumerate(groups):
        key = keys[index]
        overlaps = Counter()
        for m in group:
            if guid(m) in owners:
                old_id, old_member, old_key = owners[guid(m)]
                if same_listing(m, old_member) and (not key or not old_key or _compatible_sessions(key, old_key)):
                    overlaps[old_id] += 1
        for old_id, count in overlaps.items():
            owns_primary = any(guid(m) == old_id for m in group)
            claims.append((stamp(previous[old_id]), not owns_primary, -count, old_id, index))
        if key and key.venue != MERINOS:
            # Provider changes always require the same name, day and venue.
            for old_id, other in by_venue[key[:3]]:
                if _compatible_sessions(key, other):
                    candidates[index].append(old_id)
                    counts[old_id] += 1

    assigned, used = {}, set()
    for _, _, _, old_id, index in sorted(claims):
        if index not in assigned and old_id not in used:
            assigned[index] = previous[old_id]
            used.add(old_id)
    # If every URL changed, require a unique match in both directions.
    for index, choices in candidates.items():
        if index not in assigned and len(choices) == 1:
            old_id = choices[0]
            if counts[old_id] == 1 and old_id not in used:
                assigned[index] = previous[old_id]
                used.add(old_id)
    return assigned


def _digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False).encode()).hexdigest()


def _render(group, canonical, old):
    ordered = sorted(group, key=lambda i: (stamp(i), guid(i)))
    by_link = {i.findtext("link"): i for i in ordered}
    primary = by_link.get(old.findtext("link"), ordered[0]) if old is not None else ordered[0]
    item = copy.deepcopy(primary)
    item.find("guid").text = canonical
    earliest = min(ordered + ([old] if old is not None else []), key=stamp)
    item.find("pubDate").text = earliest.findtext("pubDate")
    if len(group) == 1 and guid(primary) == canonical and (old is None or old.find(SOURCES) is None):
        return item

    stored = E.SubElement(item, SOURCES, nsmap={"event": NS})
    for member in ordered:
        _save(stored, LISTING, member)
    if old is not None:
        active = {guid(i) for i in group}
        for member in members(old) + retired(old):
            if guid(member) not in active:
                _save(stored, HISTORY, member)
    if len(group) > 1:
        lines = []
        for m in ordered:
            label = html.escape(m.findtext("category"))
            url = m.findtext("link", "")
            if url.startswith("https://"):
                label = f'<a href="{html.escape(url, quote=True)}">{label}</a>'
            detail = html.escape(html.unescape(m.findtext("description", "")))
            lines.append(f"{label} · {detail}")
        item.find("description").text = "<br/>".join(lines)
    return item


def merge_bursa(current, previous):
    groups = grouped(current.values())
    keys = [_key(group) for group in groups]
    counts = Counter(keys)
    assigned = _match_previous(groups, keys, previous)
    result = {}
    for index, group in enumerate(groups):
        old, key = assigned.get(index), keys[index]
        if old is not None:
            canonical = guid(old)
        elif key and key.venue != MERINOS and counts[key] == 1:
            canonical = _digest(["bursa-etkinlik", key])
        else:
            canonical = guid(group[0])
        if old is None and canonical in previous:
            canonical = _digest(["bursa-etkinlik", key, sorted(guid(i) for i in group)])
        if canonical in result:
            raise ValueError("Duplicate Bursa event GUID")
        result[canonical] = _render(group, canonical, old)
    # The publisher sorts by pubDate. Keep the order within equal timestamps.
    order = {g: i for i, g in enumerate(previous)}
    return dict(sorted(result.items(), key=lambda p: (order.get(p[0], len(order)), p[0])))


def put_source_row(rows, base_guid, row):
    """A shared ticket URL can carry several distinct dates, times or halls."""
    if base_guid not in rows:
        rows[base_guid] = row
    elif rows[base_guid] != row:
        first, other = sorted((rows[base_guid], row))
        rows[base_guid] = first
        rows.setdefault(_digest([base_guid, other]), other)
