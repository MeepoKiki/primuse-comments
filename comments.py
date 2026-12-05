import json
import os
import re
import sqlite3
import time
import unicodedata
from collections import OrderedDict
from contextlib import closing
from opencc import OpenCC
from functools import lru_cache
from html import unescape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import RLock
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import Request, urlopen

def api(path, **params):
    with urlopen('http://netease:3000/' + path + '?' + urlencode(params), timeout=12) as response:
        data = json.load(response)
    if data.get('code') != 200:
        raise OSError('Upstream error')
    return data

CC = OpenCC('t2s')
CC.convert('繁體')  # Load dictionaries before the HTTP server starts its threads.


def positive_lru_cache(maxsize=2048, is_cacheable=bool):
    """Thread-safe bounded LRU cache that never poisons cache with empty/failed lookups."""
    def decorator(fn):
        store = OrderedDict()
        lock = RLock()
        def wrapper(*args):
            with lock:
                if args in store:
                    store.move_to_end(args)
                    return store[args]
            result, ok = fn(*args)
            if ok and is_cacheable(result):
                with lock:
                    store[args] = result
                    store.move_to_end(args)
                    while len(store) > maxsize:
                        store.popitem(last=False)
            return result
        wrapper.cache_clear = lambda: store.clear()
        wrapper.cache_size = lambda: len(store)
        return wrapper
    return decorator


@lru_cache(maxsize=8192)
def simplified(text):
    return CC.convert(unicodedata.normalize('NFKC', unescape(text)))


@lru_cache(maxsize=8192)
def norm(text):
    return ''.join(c for c in simplified(text).casefold() if c.isalnum())


# Verified official artist rebrands/credits not cross-linked by upstream artist directories.
ARTIST_CANONICAL_NAMES = {
    norm('A-Mei Chang'): '张惠妹',
    norm('(G)I-DLE'): 'i-dle',
    norm('KANGTA'): '安七炫',
}

DISQUALIFIED_ARTIST_RE = re.compile(
    r'(?:成员|\bof\s+|翻唱|\bcover\b|粉丝|家的|伴奏|karaoke|tribute|模仿|致敬)', re.I
)
VERSION_TAG_RE = re.compile(
    r'\b(?:live|remix|mix|edit|version|ver\.?|instrumental|inst\.?|karaoke|cover|demo\d*|acoustic|remaster(?:ed)?|bonus\s*track)\b'
    r'|(?:伴奏|现场|演唱会|音乐会|翻唱|混音|纯音乐|卡拉ok)',
    re.I,
)


def canonical_artist(name):
    return ARTIST_CANONICAL_NAMES.get(norm(name), name)


def qq_search(query, kind, limit):
    return qq_request('https://c.y.qq.com/soso/fcgi-bin/client_search_cp', {
        'w': query, 'n': limit, 'p': 1, 't': kind, 'format': 'json', 'platform': 'yqq.json',
    })['data']


def script_classes(text):
    out = set()
    for c in text:
        if not c.isalpha():
            continue
        cp = ord(c)
        if 0x3400 <= cp <= 0x9FFF or 0xF900 <= cp <= 0xFAFF:
            out.add('CJK')
        elif 0x3040 <= cp <= 0x30FF:
            out.add('KANA')
        elif 0xAC00 <= cp <= 0xD7AF or 0x1100 <= cp <= 0x11FF:
            out.add('HANGUL')
        else:
            out.add(unicodedata.name(c, '').split(' ', 1)[0] or 'OTHER')
    return out


def bilingual_names(display):
    s = simplified(display).strip()
    parts = [s]
    match = re.fullmatch(r'\s*(.+?)\s*\(([^()]+)\)\s*', s)
    if match:
        local, alternate = match.groups()
        if not DISQUALIFIED_ARTIST_RE.search(local) and not DISQUALIFIED_ARTIST_RE.search(alternate):
            sc_l, sc_r = script_classes(local), script_classes(alternate)
            # Treat a bracketed cross-script credit as an alias, not an arbitrary suffix.
            if sc_l and sc_r and sc_l != sc_r:
                parts.extend((local, alternate))
    out = {norm(part) for part in parts if norm(part)}
    for part in list(out):
        if part in ARTIST_CANONICAL_NAMES:
            out.add(norm(ARTIST_CANONICAL_NAMES[part]))
    for raw_k, canon_v in ARTIST_CANONICAL_NAMES.items():
        if norm(canon_v) in out:
            out.add(raw_k)
    return out


def catalog_artist_names(row):
    display = simplified(row['name']).strip()
    if not display or DISQUALIFIED_ARTIST_RE.search(display):
        return set()
    listed = [*(row.get('alias') or []), *(row.get('transNames') or [])]
    aliases = set()
    for n in listed:
        if n and not DISQUALIFIED_ARTIST_RE.search(simplified(n)):
            aliases.update(bilingual_names(n))
    names = {*bilingual_names(display), *aliases}
    # Split a space-separated bilingual credit only when the catalog confirms its Latin half (e.g. '艾薇 Ivy').
    for match in re.finditer(r'\s+', display):
        left, right = display[:match.start()], display[match.end():]
        for local, foreign in ((left, right), (right, left)):
            if (re.fullmatch(r'[\u3400-\u9fff]+', local) and norm(foreign) in aliases
                    and any(c.isalpha() for c in foreign)
                    and all('LATIN' in unicodedata.name(c, '') for c in foreign if c.isalpha())):
                names.add(norm(local))
    # Split concatenated LatinPrefix+CJKSuffix only when official alias[] confirms the prefix (e.g. 'G.E.M.邓紫棋').
    m_concat = re.fullmatch(r"([A-Za-z][A-Za-z0-9 .'\-&]*?)\s*([\u3400-\u9fff]{2,10})", display)
    if m_concat:
        foreign, local = m_concat.groups()
        if norm(foreign) in aliases or norm(local) in aliases:
            names.add(norm(local))
            names.add(norm(foreign))
    return names


@positive_lru_cache(maxsize=2048, is_cacheable=bool)
def artist_aliases(name):
    requested = norm(name)
    if not requested:
        return frozenset(), False
    base = set(bilingual_names(name))
    aliases = set(base)
    had_err = False
    saw_rows = False
    try:
        q_list = qq_search(name, 9, 10).get('singer', {}).get('list', [])
        if q_list:
            saw_rows = True
        for row in q_list:
            sname = row.get('singerName', '')
            if DISQUALIFIED_ARTIST_RE.search(simplified(sname)):
                continue
            names = bilingual_names(sname)
            if aliases & names:
                aliases.update(names)
    except (OSError, KeyError, ValueError):
        had_err = True
    if len(aliases) <= len(base):
        try:
            artists = api('cloudsearch', keywords=name, type=100, limit=10).get('result', {}).get('artists', [])
            if artists:
                saw_rows = True
            for row in artists:
                names = catalog_artist_names(row)
                if aliases & names:
                    aliases.update(names)
        except (OSError, KeyError, ValueError):
            had_err = True
    # Cache if we positively discovered new aliases, OR both directory lookups completed cleanly with rows.
    cache_ok = (len(aliases) > len(base)) or (not had_err and saw_rows)
    return frozenset(aliases), cache_ok


def single_artist_matches(part, credit_names):
    if not part or not part.strip():
        return False
    if bilingual_names(part) & credit_names:
        return True
    if norm(canonical_artist(part)) in {norm(canonical_artist(n)) for n in credit_names}:
        return True
    return bool(credit_names.intersection(artist_aliases(part)))


def artist_matches(artist, credits):
    if not artist:
        return True
    # Reject fan/karaoke/tribute uploader credits unless requested explicitly.
    req_s = simplified(artist)
    for c in credits:
        cs = simplified(c)
        if re.search(r'(?:家的|粉丝|karaoke|tribute|模仿|致敬)', cs, re.I) and not re.search(
            r'(?:家的|粉丝|karaoke|tribute|模仿|致敬)', req_s, re.I
        ):
            return False
    requested = norm(artist)
    expanded_credits = []
    for c in credits:
        expanded_credits.extend(p for p in re.split(r'\s*[;/；、]\s*', c) if p.strip())
    names = set().union(*(bilingual_names(n) for n in (expanded_credits or credits)))
    if bilingual_names(artist) & names or requested == ''.join(norm(n) for n in credits):
        return True
    if single_artist_matches(artist, names):
        return True
    # Navidrome multi-artist bullet ('•'): require every listed artist to match candidate credits.
    bullet_parts = [p.strip() for p in re.split(r'\s*[•·・]\s*', artist) if p.strip()]
    if len(bullet_parts) > 1:
        return all(single_artist_matches(p, names) for p in bullet_parts)
    # Preserve legacy collaboration behavior for explicit feat./&/comma credits.
    parts = re.split(r'\s*(?:[、,，;/；&＆]|\s+(?:feat\.?|ft\.?)\s+)\s*', artist, flags=re.I)
    return len(parts) > 1 and any(norm(p) in names for p in parts if p.strip())


def base_edition_album_matches(album, cand_album):
    if not album or not cand_album:
        return False
    if album_matches(album, cand_album):
        return True
    def strip_ed(a):
        s = simplified(a).strip()
        s = re.sub(
            r'\s*[\(\[]\s*(?:deluxe(?:\s+edition|\s+version)?|special\s+edition|expanded\s+edition|explicit)\s*[\)\]]\s*$',
            '',
            s,
            flags=re.I,
        )
        return norm(s)
    b1, b2 = strip_ed(album), strip_ed(cand_album)
    return bool(b1 and b2 and b1 == b2)


def album_matches(album, cand_album):
    if not album or not cand_album:
        return False
    def clean_al(a):
        s = simplified(a).strip()
        s = re.sub(r'\s*(?:-\s*(?:EP|Single)|[\(\[](?:Explicit)[\)\]])\s*$', '', s, flags=re.I)
        return s.strip()
    ia, ca = clean_al(album), clean_al(cand_album)
    nia, nca = norm(ia), norm(ca)
    if not nia or not nca:
        return False
    if nia == nca:
        return True
    for whole, target in ((ca, nia), (ia, nca)):
        m = re.fullmatch(r'\s*(.+?)\s*\(([^()]+)\)\s*', whole)
        if m and not VERSION_TAG_RE.search(m[2]) and target in (norm(m[1]), norm(m[2])):
            return True
    return False


LIVE_TAG = re.compile(r'(?:\blive\b|现场|演唱会|音乐会|unplugged|concert|影音纪录|巡回)', re.I)


def live_release_matches(title, album, cand_album, duration, cand_duration):
    if not (album and cand_album and duration and cand_duration):
        return True
    if not LIVE_TAG.search(simplified(title) + ' ' + simplified(album)):
        return True
    if base_edition_album_matches(album, cand_album):
        return True
    # An explicitly different event and different running time contradict the requested recording.
    return not LIVE_TAG.search(simplified(cand_album)) or abs(cand_duration - duration) <= 3


def version_compatible(req_title, req_album, cand_title, cand_album, cand_aliases=()):
    rt, ral = simplified(req_title), simplified(req_album)
    ct, cal = simplified(cand_title), simplified(cand_album)
    cextra = ' '.join(simplified(a) for a in cand_aliases if a)

    req_inst = bool(re.search(r'(?:伴奏|\binstrumental\b|\binst\.?\b|karaoke|off\s*vocal|卡拉ok)', rt, re.I))
    cand_inst = bool(re.search(r'(?:伴奏|\binstrumental\b|\binst\.?\b|karaoke|off\s*vocal|卡拉ok)', ct, re.I))
    if req_inst != cand_inst:
        return False

    req_live = bool(LIVE_TAG.search(rt + ' ' + ral))
    cand_live = bool(LIVE_TAG.search(ct + ' ' + cal))
    if req_live != cand_live:
        return False

    req_cover = bool(re.search(r'(?:翻唱|\bcover\b)', rt + ' ' + ral, re.I))
    cand_cover = bool(re.search(r'(?:翻唱|\bcover\b|原唱[:：])', ct + ' ' + cal + ' ' + cextra, re.I))
    if req_cover != cand_cover:
        return False
    return True


@lru_cache(maxsize=2048)
def soundtrack_credit(title):
    return re.fullmatch(r'(.+?)\s*\(\s*((?:电影|电视剧|剧集|动画)\s*《[^《》()]+》\s*(?:主题曲|片头曲|片尾曲|插曲))\s*\)', simplified(title))


def soundtrack_match(title, song_name, aliases, album_match, distance, duration):
    credit = soundtrack_credit(title)
    if not credit:
        return False
    base, description = credit.groups()
    named = simplified(song_name)
    if norm(named) == norm(base):
        return album_match and duration > 0 and distance <= 3 or any(norm(a) == norm(description) for a in aliases)
    translated = re.fullmatch(r"(.+?)\s*\(([A-Za-z][A-Za-z '\-]+)\)", named)
    if not translated or norm(translated[1]) != norm(base):
        return False
    if VERSION_TAG_RE.search(translated[2]):
        return False
    return any(norm(a) == norm(description) for a in aliases)


def bilingual_title_match(title, song_name, album_match, distance, duration):
    if not (album_match and duration > 0 and distance <= 3):
        return False
    rt, ct = simplified(title).strip(), simplified(song_name).strip()
    rn, cn = norm(rt), norm(ct)
    if not rn or not cn:
        return False
    for whole, target in ((ct, rn), (rt, cn)):
        m = re.fullmatch(r'\s*(.+?)\s*\(([^()]+)\)\s*', whole)
        if not m:
            continue
        left, right = m.groups()
        if VERSION_TAG_RE.search(left) or VERSION_TAG_RE.search(right):
            continue
        if re.search(r'(?:电影|电视剧|剧集|动画|主题曲|片头曲|片尾曲|插曲|feat\.?|ft\.?)', right, re.I):
            continue
        sc_l, sc_r = script_classes(left), script_classes(right)
        if sc_l and sc_r and sc_l != sc_r and target in (norm(left), norm(right)):
            return True
    return False


def live_album_title_match(title, req_album, song_name, album_match, distance, duration):
    if not (album_match and duration > 0 and distance <= 3):
        return False
    if not re.search(r'(?:\blive\b|现场|演唱会|音乐会|影音纪录|巡回)', simplified(req_album), re.I):
        return False
    m = re.fullmatch(r'\s*(.+?)\s*\(([^()]+)\)\s*', simplified(song_name))
    if not m:
        return False
    return norm(m[1]) == norm(title) and bool(re.search(r'(?:\blive\b|现场|演唱会|anniversary)', m[2], re.I))


def search_queries(title, artist):
    title_s = simplified(title).strip()
    bullet_parts = [simplified(canonical_artist(p.strip())) for p in re.split(r'\s*[•·・]\s*', artist) if p.strip()]
    artist_q = ' '.join(bullet_parts) if bullet_parts else simplified(canonical_artist(artist)).strip()
    yielded = set()
    def emit(q):
        q = q.strip()
        if q and q not in yielded:
            yielded.add(q)
            return q
        return None

    for candidate in (
        ' '.join(filter(None, (title_s, artist_q))),
        title_s if artist else '',
    ):
        out = emit(candidate)
        if out:
            yield out

    if artist:
        credit = soundtrack_credit(title_s)
        if credit:
            out = emit(credit[1].strip() + ' ' + artist_q)
            if out:
                yield out
        m_bi = re.fullmatch(r'\s*(.+?)\s*\(([^()]+)\)\s*', title_s)
        if m_bi and not VERSION_TAG_RE.search(m_bi[2]):
            sc_l, sc_r = script_classes(m_bi[1]), script_classes(m_bi[2])
            if sc_l and sc_r and sc_l != sc_r:
                for half in (m_bi[2], m_bi[1]):
                    out = emit(half.strip() + ' ' + artist_q)
                    if out:
                        yield out


def ranked_ids(matches):
    chosen = []
    for score, song_id, safe_alternate in sorted(matches, key=lambda match: match[0], reverse=True):
        if song_id not in chosen and (not chosen or safe_alternate):
            chosen.append(song_id)
        if len(chosen) == 2:
            break
    return tuple(chosen)


@positive_lru_cache(maxsize=2048, is_cacheable=bool)
def resolve_candidates(title, artist, album, duration):
    candidates = []
    compare_live_releases = bool(album and duration and LIVE_TAG.search(simplified(title) + ' ' + simplified(album)))
    for query in search_queries(title, artist):
        songs = api('cloudsearch', keywords=query, type=1, limit=40).get('result', {}).get('songs', [])
        matches = []
        for song in songs:
            titles = [song['name'], *(song.get('alia') or []), *(song.get('tns') or [])]
            cand_album = song.get('al', {}).get('name', '')
            al_match = album_matches(album, cand_album)
            cand_dur = song.get('dt', 0) / 1000.0
            distance = abs(cand_dur - duration) if (duration and cand_dur) else 0
            if duration and cand_dur and not al_match and distance > 15:
                continue
            if not version_compatible(title, album, song['name'], cand_album, song.get('alia') or ()):
                continue
            if not live_release_matches(title, album, cand_album, duration, cand_dur):
                continue
            exact = any(norm(title) == norm(t) for t in titles)
            alt_ok = artist and (
                soundtrack_match(title, song['name'], titles[1:], al_match, distance, duration)
                or bilingual_title_match(title, song['name'], al_match, distance, duration)
                or live_album_title_match(title, album, song['name'], al_match, distance, duration)
            )
            if not exact and not alt_ok:
                continue
            credits = [a['name'] for a in song.get('ar', [])]
            if not artist_matches(artist, credits):
                continue
            ed_match = base_edition_album_matches(album, cand_album)
            second_safe = bool(exact and ed_match and duration > 0 and cand_dur > 0 and distance <= 2)
            same_live_recording = bool(compare_live_releases and ed_match and cand_dur and distance <= 3)
            matches.append(((same_live_recording, exact, al_match, -distance), song['id'], second_safe))
        candidates.extend(matches)
        # A close title in the first search may be a different concert. Try the remaining
        # existing queries before choosing it, unless the release and duration agree.
        if matches and (not compare_live_releases or any(score[0] for score, _, _ in matches)):
            break
    result = ranked_ids(candidates)
    return result, bool(result)


def resolve(title, artist, album, duration):
    cands = resolve_candidates(title, artist, album, duration)
    return cands[0] if cands else None


def qq_request(endpoint, params, timeout=6):
    request = Request(endpoint + '?' + urlencode(params), headers={
        'Referer': 'https://y.qq.com/', 'User-Agent': 'Mozilla/5.0',
    })
    with urlopen(request, timeout=timeout) as response:
        try:
            data = json.load(response)
        except ValueError as exc:
            raise OSError('Invalid QQ Music response') from exc
    if data.get('code') != 0:
        raise OSError('QQ Music unavailable')
    return data


@positive_lru_cache(maxsize=1024, is_cacheable=bool)
def resolve_qq_candidates(title, artist, album, duration):
    candidates = []
    compare_live_releases = bool(album and duration and LIVE_TAG.search(simplified(title) + ' ' + simplified(album)))
    for query in search_queries(title, artist):
        songs = qq_search(query, 0, 30)['song']['list']
        matches = []
        for song in songs:
            cand_album = song.get('albumname', '')
            al_match = album_matches(album, cand_album)
            cand_dur = song.get('interval', 0)
            distance = abs(cand_dur - duration) if (duration and cand_dur) else 0
            if duration and cand_dur and not al_match and distance > 15:
                continue
            if not version_compatible(title, album, song['songname'], cand_album):
                continue
            if not live_release_matches(title, album, cand_album, duration, cand_dur):
                continue
            exact = norm(song['songname']) == norm(title)
            alt_ok = artist and (
                soundtrack_match(title, song['songname'], [], al_match, distance, duration)
                or bilingual_title_match(title, song['songname'], al_match, distance, duration)
                or live_album_title_match(title, album, song['songname'], al_match, distance, duration)
            )
            if not exact and not alt_ok:
                continue
            if not artist_matches(artist, [s['name'] for s in song['singer']]):
                continue
            ed_match = base_edition_album_matches(album, cand_album)
            second_safe = bool(exact and ed_match and duration > 0 and cand_dur > 0 and distance <= 2)
            same_live_recording = bool(compare_live_releases and ed_match and cand_dur and distance <= 3)
            matches.append(((same_live_recording, exact, al_match, -distance), song['songid'], second_safe))
        candidates.extend(matches)
        # A close title in the first search may be a different concert. Try the remaining
        # existing queries before choosing it, unless the release and duration agree.
        if matches and (not compare_live_releases or any(score[0] for score, _, _ in matches)):
            break
    result = ranked_ids(candidates)
    return result, bool(result)


def resolve_qq(title, artist, album, duration):
    cands = resolve_qq_candidates(title, artist, album, duration)
    return cands[0] if cands else None


def quick_album_matches(album, cand_album):
    if base_edition_album_matches(album, cand_album):
        return True
    # Some labels issue the same album with a member name on the packaging.
    edition = re.fullmatch(r'(.+?)\s*\(([\w -]+?) Special Version\)\s*', album, re.I)
    return bool(edition and not VERSION_TAG_RE.search(edition[2]) and norm(cand_album)
                and norm(edition[1]) == norm(cand_album))


def quick_qq_song(title, artist, album, duration):
    """Confirm a unique suggestion against the full recording metadata."""
    if not (norm(title) and norm(artist) and album and duration > 0):
        return None
    query = next(search_queries(title, artist))
    try:
        hints = qq_request('https://c.y.qq.com/splcloud/fcgi-bin/smartbox_new.fcg',
                           {'key': query, 'format': 'json', 'platform': 'yqq.json'}, timeout=1.5)
        matches = [r for r in hints['data']['song']['itemlist']
                   if norm(r['name']) == norm(title) and norm(r['singer']) == norm(artist)]
        if len(matches) != 1:
            return None
        hint = matches[0]
        payload = {'comm': {'ct': 24, 'cv': 0, 'format': 'json'},
                   'req': {'module': 'music.pf_song_detail_svr', 'method': 'get_song_detail_yqq',
                           'param': {'song_mid': hint['mid']}}}
        detail = qq_request('https://u.y.qq.com/cgi-bin/musicu.fcg',
                            {'data': json.dumps(payload)}, timeout=1.5)['req']
        if detail['code'] != 0:
            return None
        song = detail['data']['track_info']
        names = [s['name'] for s in song['singer']]
        cand_album = song['album']['name']
        edition_title = song.get('title') or song['name']
        if (song['id'] > 0 and song['id'] == int(hint['id']) and song['mid'] == hint['mid']
                and norm(edition_title) == norm(title) and len(names) == 1 and norm(names[0]) == norm(artist)
                and song['interval'] > 0 and abs(song['interval'] - duration) <= 2
                and version_compatible(title, album, edition_title, cand_album)
                and quick_album_matches(album, cand_album)):
            return song['id']
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        pass
    return None


@positive_lru_cache(maxsize=1024)
def initial_qq_candidates(*track):
    song = quick_qq_song(*track)
    candidates = (song,) if song else resolve_qq_candidates(*track)
    return candidates, bool(candidates)


def qq_candidates_for_comments(track):
    initial = initial_qq_candidates(*track)
    yield from initial
    # Reached only if the initial candidates had no comments. Keep the full
    # catalogue search's alternate-edition fallback, skipping IDs already read.
    if initial:
        yield from (song for song in resolve_qq_candidates(*track) if song not in initial)


def qq_comments(song, sort, page, size, seq):
    payload = {
        'comm': {'ct': 24, 'cv': 0, 'format': 'json'},
        'req': {
            'module': 'music.globalComment.CommentRead',
            'method': 'GetNewCommentList' if sort == 'latest' else 'GetHotCommentList',
            'param': {'BizType': 1, 'BizId': str(song), 'HotType': 1, 'PicEnable': 1,
                      'PageNum': page - 1, 'PageSize': size, 'LastCommentSeqNo': seq},
        },
    }
    result = qq_request('https://u.y.qq.com/cgi-bin/musicu.fcg',
                        {'data': json.dumps(payload, separators=(',', ':'))})['req']
    if result['code'] != 0 or result['data'].get('SubCode', 0) != 0:
        raise OSError('QQ Music comments unavailable')
    data = result['data']
    listing = data['CommentList']
    rows = listing['Comments']
    comments = [{
        'commentId': 'qq-' + str(row['CmId']), 'content': row['Content'],
        'user': {'nickname': row.get('Nick'), 'avatarUrl': row.get('Avatar')},
        'time': row['PubTime'] * 1000, 'likedCount': row.get('PraiseNum', 0),
    } for row in rows if row.get('Content', '').strip()]
    has_more = bool(rows and listing['HasMore'])
    return {'source': 'qq', 'songId': song, 'total': data.get('TotalCmNum', listing['Total']),
            'comments': comments, 'hasMore': has_more,
            'nextCursor': f'qq:{song}:{rows[-1]["SeqNo"]}' if has_more else ''}


# Verified NetEase Cloud Music bracketed emoji lexicon:
# 1) Official web core_*.js i0O table (59 non-numeric entries; bare numeric '[18]' excluded
#    so ordinary numbered brackets stay intact).
# 2) Real-sample-verified NetEase mobile comment panel / Duoduo / Eggy Party tokens observed in
#    live comment payloads; unverified guesses and non-emoji tags ('[VIP]', '[音频]') are omitted.
NETEASE_EMOJIS = {
    # Official NetEase web core_*.js lexicon (s1.music.126.net/style/web2/emt/emoji_{ID}.png)
    '大笑': '😃', '可爱': '😊', '憨笑': '☺️', '色': '😍', '亲亲': '😘', '惊恐': '😱',
    '流泪': '😢', '亲': '😚', '呆': '😳', '哀伤': '😔', '呲牙': '😁', '吐舌': '😝',
    '撇嘴': '😒', '怒': '😡', '奸笑': '😏', '汗': '😓', '痛苦': '😖', '惶恐': '😰',
    '生病': '😨', '口罩': '😷', '大哭': '😭', '晕': '😵', '发怒': '👿', '开心': '😄',
    '鬼脸': '😜', '皱眉': '😞', '流感': '😪', '爱心': '❤️', '心碎': '💔', '钟情': '💘',
    '星星': '⭐', '生气': '💢', '便便': '💩', '强': '👍', '弱': '👎', '拜': '🙏',
    '牵手': '👫', '跳舞': '👯', '禁止': '🙅', '这边': '💁', '爱意': '💏', '示爱': '💑',
    '嘴唇': '💋', '狗': '🐶', '猫': '🐱', '猪': '🐷', '兔子': '🐰', '小鸡': '🐤',
    '公鸡': '🐔', '幽灵': '👻', '圣诞': '🎅', '外星': '👽', '钻石': '💎', '礼物': '🎁',
    '男孩': '👦', '女孩': '👧', '蛋糕': '🎂', '圈': '⭕', '叉': '❌',
    # Real-sample-verified NetEase mobile comment panel & Duoduo / Eggy Party built-in emojis
    '爆笑': '🤣', '笑哭了': '😂', '笑了': '😆', '偷笑': '🤭', '捂脸': '🤦',
    '哭哭': '😭', '好听哭了': '😭', '感动': '🥹', '抱抱你': '🤗',
    '红心': '❤️', '心动': '💓', '亲吻': '😘', '害羞': '😊', '装可爱': '🥰',
    '星星眼': '🤩', '期待': '🤩', '许愿': '🙏', '认可': '👍', '很棒': '👏',
    '打Call': '🙌', '庆祝': '🎉', '嗨起来': '🥳', '欣赏音乐': '🎧', 'EMO听歌': '😔',
    '提问': '🤔', '愤怒': '😡', '难过': '🙁', '唉': '😔', '乞求': '🥺', '头秃': '🤯',
    '旺柴': '🐶',
    '多多大哭': '😭', '多多大笑': '😄', '多多耍酷': '😎',
    '多多瞌睡': '😴', '多多比耶': '✌️', '多多捂脸': '🤦',
    '蛋仔大笑': '😄', '蛋仔喜欢': '😍',
}

URL_SCHEME_RE = re.compile(r'https?://', re.I)
URL_STOP_CHARS = frozenset('<>"（）《》【】，。！？；：“”‘’')
SUPPORTED_REPLY_KEYS = ('beReplied', 'replies', 'children', 'subComments')


def _scan_url_end(text, start, scheme_end):
    wrapped_paren = start > 0 and text[start - 1] == '('
    wrapped_bracket = start > 0 and text[start - 1] == '['
    wrapped_apos = start > 0 and text[start - 1] == "'"
    paren_depth = 0
    bracket_depth = 0
    i = scheme_end
    n = len(text)
    while i < n:
        ch = text[i]
        if ch.isspace() or ch in URL_STOP_CHARS:
            break
        if ch == "'" and wrapped_apos:
            break
        if ch == '(':
            paren_depth += 1
        elif ch == ')':
            if paren_depth > 0:
                paren_depth -= 1
            elif wrapped_paren:
                break
        elif ch == '[':
            bracket_depth += 1
        elif ch == ']':
            if bracket_depth > 0:
                bracket_depth -= 1
            elif wrapped_bracket:
                break
        i += 1
    return i


def render_netease_emojis(text):
    if not isinstance(text, str) or '[' not in text:
        return text
    out = []
    pos = 0
    n = len(text)
    while pos < n:
        b_idx = text.find('[', pos)
        if b_idx == -1:
            out.append(text[pos:])
            break
        m_url = URL_SCHEME_RE.search(text, pos)
        if m_url is not None and m_url.start() < b_idx:
            url_end = _scan_url_end(text, m_url.start(), m_url.end())
            out.append(text[pos:url_end])
            pos = url_end
            continue
        out.append(text[pos:b_idx])
        close_idx = text.find(']', b_idx + 1)
        if close_idx == -1:
            out.append(text[b_idx:])
            break
        inner = text[b_idx + 1:close_idx]
        if '\n' in inner or '\r' in inner or '[' in inner:
            out.append('[')
            pos = b_idx + 1
            continue
        out.append(NETEASE_EMOJIS.get(inner, text[b_idx:close_idx + 1]))
        pos = close_idx + 1
    return ''.join(out)


def format_netease_comment(comment):
    if not isinstance(comment, dict):
        return comment
    out = dict(comment)
    if isinstance(out.get('content'), str):
        out['content'] = render_netease_emojis(out['content'])
    for rkey in SUPPORTED_REPLY_KEYS:
        replies = out.get(rkey)
        if isinstance(replies, list) and replies:
            new_replies = []
            for item in replies:
                if isinstance(item, dict):
                    rcopy = dict(item)
                    for ckey in ('content', 'text', 'body'):
                        if ckey in rcopy and isinstance(rcopy[ckey], str):
                            rcopy[ckey] = render_netease_emojis(rcopy[ckey])
                            break
                    new_replies.append(rcopy)
                else:
                    new_replies.append(item)
            out[rkey] = new_replies
    return out


# Official alternate titles, scoped to the artist to avoid unrelated namesakes.
TRACK_TITLE_ALIASES = {
    (norm(artist), norm(title)): '甲乙丙丁 (你我怎么两清)'
    for artist in ('李佳薇', 'Jess Lee')
    for title in ('甲乙丙丁 Strangers', 'Strangers 甲乙丙丁', '甲乙丙丁')
}
for credit in ('邓紫棋', 'G.E.M.邓紫棋'):
    TRACK_TITLE_ALIASES[norm(credit), norm('Against the Wind')] = '一路逆风'
    TRACK_TITLE_ALIASES[norm(credit), norm('Play On')] = '任天堂'

# The compilation's synced lyrics identify this recording despite its transposed title.
RELEASE_TITLE_CORRECTIONS = {
    (norm('周深'), norm('愿得一人心'), norm('深深爱你'), seconds): '愿得一心人'
    for seconds in (301, 302)
}


def netease_comments_page(song, sort, page, size, raw_cursor):
    data = api('comment/new', type=0, id=song, pageNo=page, pageSize=size,
               sortType=3 if sort == 'latest' else 2, cursor=raw_cursor or '0')['data']
    comments = [format_netease_comment(c) for c in (data.get('comments') or []) if str(c.get('content') or '').strip()]
    has_more = bool(comments and data.get('hasMore', False))
    raw_next = str(data.get('cursor') or '')
    return {
        'source': 'netease',
        'songId': song,
        'comments': comments,
        'total': data.get('totalCount'),
        'hasMore': has_more,
        'nextCursor': f'ne:{song}:{raw_next}' if (has_more and raw_next) else '',
    }


INDEX_PATH = os.environ.get('PRIMUSE_MATCH_INDEX')
INDEX_TTL = 30 * 86400


def initialize_index(path):
    with closing(sqlite3.connect(path)) as db:
        db.executescript("""
            CREATE TABLE IF NOT EXISTS matches (
                track TEXT NOT NULL, sort TEXT NOT NULL, source TEXT NOT NULL,
                song INTEGER NOT NULL, checked INTEGER NOT NULL,
                PRIMARY KEY(track,sort)) WITHOUT ROWID;
            CREATE TABLE IF NOT EXISTS excluded (
                track TEXT NOT NULL, source TEXT NOT NULL, song INTEGER NOT NULL,
                PRIMARY KEY(track,source,song)) WITHOUT ROWID;
            CREATE TABLE IF NOT EXISTS catalog_titles (
                track TEXT PRIMARY KEY, title TEXT NOT NULL, artist TEXT NOT NULL,
                album TEXT NOT NULL) WITHOUT ROWID;
        """)


def index_query(sql, args):
    try:
        with closing(sqlite3.connect(INDEX_PATH, timeout=0.2, isolation_level=None)) as db:
            return db.execute(sql, args).fetchone()
    except sqlite3.Error:
        # Serving live comments still works when the optional index is offline.
        return None


def track_key(track):
    return json.dumps(track, ensure_ascii=False, separators=(',', ':'))


_OST_SUFFIX = re.compile(r'[\(\[][^()\[\]]*《[^》]+》[^()\[\]]*(?:曲|歌)[)\]]', re.I)
_EN_OST = re.compile(r'\((?:interlude song from motion picture|(?:original )?tv series|original soundtrack)\s+[^()]+\)', re.I)
_FEATURE = re.compile(r'[\(\[]\s*(?:feat\.?|ft\.?)\s+(.+)[)\]]\s*$', re.I)


def recording_credit(title, artists):
    title = _EN_OST.sub(' ', _OST_SUFFIX.sub(' ', simplified(title))).strip()
    guest = _FEATURE.search(title)
    credits = [simplified(a) for a in artists]
    if guest:
        credits.append(guest[1])
        title = title[:guest.start()].strip()
    title = re.sub(r'\((?:伴奏(?:版)?|纯音乐|instrumental|inst\.?)\)', ' (Instrumental)', title, flags=re.I)
    title = re.sub(r'\s*\(single\)$', '', title, flags=re.I)
    names = {norm(n) for credit in credits for n in re.split(r'\s*(?:[•、,，;；]|\s[&/]\s)\s*', credit) if norm(n)}
    return title, names


def catalog_page(endpoint, params):
    url = 'https://itunes.apple.com/' + endpoint + '?' + urlencode(params)
    with urlopen(url, timeout=2) as response:
        return json.load(response)['results']


@positive_lru_cache(maxsize=512)
def regional_names(title, artist, album, duration):
    """Accept localized names only across identical store track and artist IDs."""
    try:
        base, _ = recording_credit(title, [artist])
        found = catalog_page('search', dict(term=base+' '+artist, country='us', entity='song', limit=8))
        matches = {r['trackId']:r for r in found if r.get('kind')=='song'
                   and norm(r['trackName']) == norm(title) and norm(r['artistName']) == norm(artist)
                   and album_matches(album, r['collectionName'])
                   and abs(r['trackTimeMillis']/1000-duration)<=2}
        if len(matches)!=1:
            return (), False
        row = next(iter(matches.values()))
        translated = catalog_page('lookup', dict(id=row['trackId'], country='tw', lang='zh_tw'))
        result = tuple((v['trackName'],v['artistName'],v['collectionName'],duration) for v in translated
                       if v.get('trackId')==row['trackId'] and v.get('artistId')==row.get('artistId')
                       and row.get('artistId') and abs(v['trackTimeMillis']-row['trackTimeMillis'])<=1000
                       and (v['trackName'],v['artistName'],v['collectionName'])!=(title,artist,album))
        return result, bool(result)
    except (OSError, ValueError, KeyError, TypeError):
        return (), False


def recording_agrees(track, title, credits, album, seconds):
    t, a, b, d = track
    base, people = recording_credit(t, [a])
    candidate, singers = recording_credit(title, credits)
    specific_release = LIVE_TAG.search(simplified(t+' '+b)) or re.search(r'\bremix\b|混音', base, re.I)
    return (bool(people) and people == singers and norm(base) == norm(candidate)
            and seconds > 0 and abs(seconds-d)<=2.5
            and version_compatible(base,b,candidate,album)
            and (not specific_release or base_edition_album_matches(b,album)))


@positive_lru_cache(maxsize=512)
def regional_qq_candidate(title, artist, album, duration):
    track = title, artist, album, duration
    base, _ = recording_credit(title, [artist])
    try:
        data = qq_request('https://c.y.qq.com/splcloud/fcgi-bin/smartbox_new.fcg',
                          {'key':base+' '+artist,'format':'json','platform':'yqq.json'}, timeout=2)
        hints = [h for h in data['data']['song']['itemlist']
                 if norm(recording_credit(h['name'],[])[0]) == norm(base)]
        if not hints or len(hints)>4:
            return None, False
        payload = {'comm':{'ct':24,'cv':0,'format':'json'}}
        for i,h in enumerate(hints):
            payload[str(i)] = {'module':'music.pf_song_detail_svr','method':'get_song_detail_yqq',
                               'param':{'song_mid':h['mid']}}
        data = qq_request('https://u.y.qq.com/cgi-bin/musicu.fcg',{'data':json.dumps(payload)}, timeout=2)
        matches = set()
        for i,h in enumerate(hints):
            row=data[str(i)]['data']['track_info']
            if (row['mid']==h['mid'] and row['id']==int(h['id'])
                    and recording_agrees(track,row.get('title') or row['name'],[a['name'] for a in row['singer']],
                                         row['album']['name'],row['interval'])):
                matches.add(row['id'])
        if len(matches)==1:
            return matches.pop(), True
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return None, False


@positive_lru_cache(maxsize=512)
def regional_candidates(title,artist,album,duration):
    track = title,artist,album,duration
    base,_ = recording_credit(title,[artist])
    query = base+' '+artist
    ranked = []
    try:
        songs = api('cloudsearch', keywords=query, type=1, limit=30)['result'].get('songs', [])
        for r in songs:
            al = r.get('al',{}).get('name','')
            if recording_agrees(track,r['name'],[a['name'] for a in r['ar']],al,r.get('dt',0)/1000):
                ranked.append((album_matches(album,al),r['id']))
    except (OSError, ValueError, KeyError, TypeError):
        pass
    if ranked:
        best = max(score for score,_ in ranked)
        ids = {sid for score,sid in ranked if score==best}
        if len(ids)==1:
            return (('netease',ids.pop()),), True
    # The full QQ resolver still runs if these precise checks find no usable candidate.
    return (), False


def regional_comments(track,sort,size,skip):
    def variants():
        if INDEX_PATH:
            row = index_query('SELECT title,artist,album FROM catalog_titles WHERE track=?', (track_key(track),))
            if row:
                yield (*row, track[3])
        base,_ = recording_credit(track[0],[track[1]])
        if base != simplified(track[0]):
            yield track
        yield from regional_names(*track)
    for alternate in variants():
        for source,sid in regional_candidates(*alternate):
            if (source,sid)!=skip:
                try:
                    page = netease_comments_page(sid,sort,1,size,'')
                except (OSError, KeyError, ValueError):
                    continue
                if page['comments']:
                    return page
        sid = regional_qq_candidate(*alternate)
        if sid and ('qq',sid)!=skip:
            try:
                page=qq_comments(sid,sort,1,size,'')
            except (OSError, KeyError, ValueError):
                continue
            if page['comments']:
                return page


def get_comments(track, sort, page, size, cursor):
    original = track
    title, artist, album, duration = track
    artist_title = norm(artist), norm(title)
    title = RELEASE_TITLE_CORRECTIONS.get((*artist_title, norm(album), duration),
                                          TRACK_TITLE_ALIASES.get(artist_title, title))
    track = title, artist, album, duration

    # Explicit source+songId cursor keeps pagination pinned to the exact page-1 track.
    if cursor.startswith('ne:'):
        parts = cursor.split(':', 2)
        if len(parts) == 3 and parts[1].isdigit():
            return netease_comments_page(int(parts[1]), sort, page, size, parts[2])
    if cursor.startswith('qq:'):
        rest = cursor[3:]
        if ':' in rest:
            sid_s, seq = rest.split(':', 1)
            if sid_s.isdigit():
                return qq_comments(int(sid_s), sort, page, size, seq)
        song = resolve_qq(*track)
        if song:
            return qq_comments(song, sort, page, size, rest)
        return {'comments': [], 'total': 0, 'hasMore': False}

    if not (INDEX_PATH and page == 1 and not cursor and all(original) and duration > 0):
        return search_comments(track, sort, page, size, cursor)

    key = track_key(original)
    order = 'latest' if sort == 'latest' else 'hot'
    link = index_query('SELECT source,song FROM matches WHERE track=? AND sort=? AND checked>=?',
                       (key, order, int(time.time()) - INDEX_TTL))
    missed = None
    error = None
    if link:
        source, song = link
        try:
            if source == 'netease':
                missed = netease_comments_page(song, sort, page, size, '')
            elif source == 'qq':
                missed = qq_comments(song, sort, page, size, '')
            if missed and missed['comments']:
                return missed
        except (OSError, KeyError, ValueError) as exc:
            error = exc
        if missed is not None:
            index_query('DELETE FROM matches WHERE track=? AND sort=? AND source=? AND song=?',
                        (key, order, source, song))
    result = search_comments(track, sort, page, size, cursor, skip=link)
    if result['comments']:
        source, song = result['source'], result['songId']
        index_query('''INSERT OR REPLACE INTO matches (track,sort,source,song,checked)
                       SELECT ?,?,?,?,? WHERE NOT EXISTS
                       (SELECT 1 FROM excluded WHERE track=? AND source=? AND song=?)''',
                    (key, order, source, song, int(time.time()), key, source, song))
        return result
    if error is not None:
        raise OSError('Indexed comments unavailable') from error
    return missed or result


def search_comments(track, sort, page, size, cursor, skip=None):
    try:
        original = primary_comments(track,sort,page,size,cursor,skip)
    except (OSError, KeyError) as exc:
        original = None
        upstream_error = exc
    if original is not None and original['comments']:
        return original
    if page == 1 and not cursor and all(track) and track[3] > 0:
        try:
            localized = regional_comments(track,sort,size,skip)
            if localized:
                return localized
        except (OSError, KeyError, ValueError):
            pass
    if original is None:
        raise upstream_error
    return original


def primary_comments(track, sort, page, size, cursor, skip):
    for song in resolve_candidates(*track):
        if skip == ('netease', song):
            continue
        res = netease_comments_page(song, sort, page, size, cursor)
        if res['comments'] or page > 1:
            return res

    qq_cands = qq_candidates_for_comments(track)
    first_qq_empty = None
    for song in qq_cands:
        if skip == ('qq', song):
            continue
        res = qq_comments(song, sort, page, size, '')
        if res['comments'] or page > 1:
            return res
        if first_qq_empty is None:
            first_qq_empty = res
    if first_qq_empty is not None:
        return first_qq_empty
    return {'comments': [], 'total': 0, 'hasMore': False}


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        url = urlsplit(self.path)
        if url.path.rstrip('/') != '/primuse/comments':
            return self.respond(404, {'error': 'Unknown endpoint'})
        try:
            if len(self.path) > 4096:
                raise ValueError()
            params = parse_qs(url.query, max_num_fields=16)
            def field(key, default=''):
                return params.get(key, [default])[0].strip()
            title = field('title')
            if not title:
                return self.respond(400, {'error': 'Missing title'})
            page = max(1, int(field('page', '1')))
            size = min(100, max(1, int(field('limit', '20'))))
            track = title, field('artist'), field('album'), int(field('duration', '0'))
            self.respond(200, get_comments(track, field('sort'), page, size, field('cursor')))
        except ValueError:
            self.respond(400, {'error': 'Invalid parameters'})
        except (OSError, KeyError):
            self.respond(502, {'error': 'Music service unavailable'})

    def respond(self, code, data):
        body = json.dumps(data, ensure_ascii=False, separators=(',', ':')).encode()
        self.send_response(code)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt, *args):
        pass


if __name__ == '__main__':
    if INDEX_PATH:
        try:
            initialize_index(INDEX_PATH)
        except sqlite3.Error:
            INDEX_PATH = None
    ThreadingHTTPServer(('0.0.0.0', 8080), Handler).serve_forever()
