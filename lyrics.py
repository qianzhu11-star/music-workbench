"""Small local/LRC helpers and conservative, read-only lyric-provider adapters.

Independent implementation using public HTTP interfaces; no audio is uploaded.
"""
import hashlib
import re
import time
import unicodedata
from bisect import bisect_right
from dataclasses import dataclass
from pathlib import Path

from mutagen import File as AudioFile
from ui_state import read_json, write_json

MAX_TEXT = 256 * 1024
STAMP = re.compile(r'\[(?:(\d{1,2}):)?(\d{1,3}):([0-5]?\d)(?:[.:](\d{1,3}))?\]')
METADATA = re.compile(r'^\[(?:ar|ti|al|by|re|ve|length|offset):.*?\]$', re.I)


@dataclass
class LyricDocument:
    lines: list
    times: list
    synced: bool

    def index_at(self, position, adjustment=0):
        return bisect_right(self.times, position + adjustment) - 1 if self.synced else -1


def parse_lyrics(text):
    text = str(text or '')[:MAX_TEXT].lstrip('\ufeff').replace('\r', '')
    offset = re.search(r'\[offset:([+-]?\d+)\]', text, re.I)
    offset = int(offset.group(1)) if offset else 0
    timed, plain = [], []
    for line in text.splitlines()[:2000]:
        matches = list(STAMP.finditer(line))
        if matches:
            content = STAMP.sub('', line).strip()
            # Ignore word-level karaoke markers while retaining their text.
            content = re.sub(r'<\d+:\d+(?:\.\d+)?>', '', content)
            for stamp in matches:
                hours, minutes, seconds, fraction = stamp.groups()
                milliseconds = (int(hours or 0) * 3600 + int(minutes) * 60 + int(seconds)) * 1000
                milliseconds += int((fraction or '0').ljust(3, '0')) - offset
                timed.append((milliseconds, content))
        elif line.strip() and not METADATA.match(line.strip()):
            plain.append(line.strip())
    if timed:
        merged = {}
        for timestamp, content in sorted(timed):
            if content and content not in merged.setdefault(timestamp, []): merged[timestamp].append(content)
            else: merged.setdefault(timestamp, [])
        times = sorted(merged)
        return LyricDocument(['\n'.join(merged[point]) or '♪' for point in times], times, True)
    return LyricDocument(plain, [], False)


def decode_lyrics(data):
    if len(data) > MAX_TEXT: raise ValueError('歌词文件过大（上限 256 KB）')
    encodings = ('utf-16', 'utf-8-sig', 'gb18030') if data.startswith((b'\xff\xfe', b'\xfe\xff')) else ('utf-8-sig', 'gb18030')
    for encoding in encodings:
        try: return data.decode(encoding)
        except UnicodeError: pass
    raise ValueError('无法读取歌词编码，请使用 UTF-8 或 GB18030')


def read_lyric_file(path):
    with Path(path).open('rb') as stream: return decode_lyrics(stream.read(MAX_TEXT + 1))


def local_lyrics(path):
    audio_path = Path(path)
    for suffix in ('.lrc', '.LRC', '.txt'):
        candidate = audio_path.with_suffix(suffix)
        try:
            text = read_lyric_file(candidate)
            if parse_lyrics(text).lines: return {'text': text, 'source': '同名歌词文件'}
        except (OSError, ValueError): pass
    try:
        audio = AudioFile(path)
        if audio is None or not audio.tags: return None
        values = []
        for key, value in audio.tags.items():
            if str(key).lower().split(':')[0] in {'lyrics', 'unsyncedlyrics', 'syncedlyrics', '©lyr', 'uslt'}:
                raw = getattr(value, 'text', value)
                values.extend(raw if isinstance(raw, list) else [raw])
        for value in values:
            text = str(value)[:MAX_TEXT]
            if parse_lyrics(text).lines: return {'text': text, 'source': '歌曲内嵌歌词'}
    except Exception: pass
    return None


class LyricCache:
    def __init__(self, directory): self.directory = Path(directory)

    def path(self, track):
        path = Path(track['path'])
        try:
            stat = path.stat()
            identity = f'{path.resolve()}|{stat.st_size}|{stat.st_mtime_ns}'
        except OSError: identity = str(path.resolve())
        return self.directory / (hashlib.sha256(identity.encode('utf-8')).hexdigest() + '.json')

    def get(self, track):
        path = self.path(track)
        try:
            if path.stat().st_size > MAX_TEXT * 3: return {}
        except OSError: return {}
        value = read_json(path)
        if not value.get('text') and time.time() - value.get('saved_at', 0) > 3600: return {}
        return value

    def save(self, track, result):
        if len(str(result.get('text', ''))) > MAX_TEXT: raise ValueError('歌词内容过大')
        self.directory.mkdir(parents=True, exist_ok=True)
        write_json(self.path(track), {**result, 'saved_at': time.time()})
        # Private, regenerable lyric cache only. Do not touch any song or sidecar.
        files = sorted(self.directory.glob('*.json'), key=lambda file: file.stat().st_mtime, reverse=True)
        for file in files[500:]: file.unlink(missing_ok=True)


def normalized(value):
    return ''.join(char for char in unicodedata.normalize('NFKC', str(value)).casefold() if char.isalnum())


def compatible(track, title, artist, duration):
    if normalized(track['title']) != normalized(title): return False
    expected, actual = normalized(track.get('artist', '')), normalized(artist)
    if expected and expected != actual:
        # Multiple credited artists can use different separators/order.
        expected_parts = {normalized(part) for part in re.split(r'[/、,&;]| feat\.? ', track['artist'], flags=re.I) if normalized(part)}
        actual_parts = {normalized(part) for part in re.split(r'[/、,&;]| feat\.? ', str(artist), flags=re.I) if normalized(part)}
        if expected_parts != actual_parts: return False
    seconds = track.get('duration', 0) / 1000
    # No artist means we need a precise duration to avoid namesake songs.
    if not expected and (not seconds or not duration): return False
    if seconds and duration and abs(seconds - duration) > 4: return False
    return True


class SearchCancelled(Exception): pass


class LyricProviders:
    """Sequential requests, bounded payloads, per-host backoff; used off the UI thread."""
    USER_AGENT = 'MusicWorkbench/1.3 (https://github.com/qianzhu11-star/music-workbench)'

    def __init__(self, cooldowns=None):
        self.cooldowns = cooldowns if cooldowns is not None else {}
        self.had_error = False

    def fetch(self, session, url, params, cancelled):
        if cancelled(): raise SearchCancelled()
        host = url.split('/')[2]
        if time.time() < self.cooldowns.get(host, 0):
            self.had_error = True
            return None
        try:
            with session.get(url, params=params, timeout=(3, 4), stream=True,
                             headers={'User-Agent': self.USER_AGENT, 'Accept': 'application/json'}) as response:
                if response.status_code in (429, 503):
                    try: seconds = max(1, int(response.headers.get('Retry-After', 60)))
                    except ValueError: seconds = 60
                    self.cooldowns[host] = time.time() + seconds + 1
                    self.had_error = True
                    return None
                if response.status_code == 404: return None
                response.raise_for_status()
                chunks, size = [], 0
                for chunk in response.iter_content(16384):
                    if cancelled(): raise SearchCancelled()
                    size += len(chunk)
                    if size > 2 * 1024 * 1024: raise ValueError('Lyrics response too large')
                    chunks.append(chunk)
                import json
                return json.loads(b''.join(chunks))
        except SearchCancelled: raise
        except Exception:
            self.had_error = True
            return None

    def search(self, track, cancelled=lambda: False):
        import requests
        if not track.get('title'): return {'error': '缺少歌名，请点“找词”校正'}
        self.had_error = False
        with requests.Session() as session:
            # Metadata only; never transmit audio, local file paths, or user cookies.
            result = self.netease(session, track, cancelled)
            if result: return result
            if cancelled(): raise SearchCancelled()
            result = self.lrclib(session, track, cancelled)
            if result: return result
        return {'error': '歌词服务暂不可用，可重试或导入 LRC'} if self.had_error else {'missing': True}

    def netease(self, session, track, cancelled):
        data = self.fetch(session, 'https://music.163.com/api/search/get/web',
                          {'s': track['title'] + ' ' + track.get('artist', ''), 'type': 1, 'limit': 8, 'offset': 0}, cancelled)
        songs = ((data.get('result') or {}).get('songs') or []) if isinstance(data, dict) else []
        candidates = []
        for song in songs:
            artist = ' / '.join(person.get('name', '') for person in song.get('artists', song.get('ar', [])))
            duration = song.get('duration', song.get('dt', 0)) / 1000
            if compatible(track, song.get('name', ''), artist, duration): candidates.append(song)
        candidates.sort(key=lambda song: abs(song.get('duration', song.get('dt', 0)) - track.get('duration', 0)))
        for song in candidates[:2]:
            data = self.fetch(session, 'https://music.163.com/api/song/lyric',
                              {'id': song['id'], 'lv': -1, 'kv': -1, 'tv': -1}, cancelled)
            if not isinstance(data, dict): continue
            text = (data.get('lrc') or {}).get('lyric', '')
            # Some records contain only a malformed composer credit, not lyrics.
            if text and len(parse_lyrics(text).lines) >= 2 and len(text) <= MAX_TEXT:
                return {'text': text, 'source': '网易云', 'provider_id': str(song['id'])}
        return None

    def lrclib(self, session, track, cancelled):
        params = {'track_name': track['title'], 'artist_name': track.get('artist', '')}
        if track.get('album'): params['album_name'] = track['album']
        seconds = track.get('duration', 0) / 1000
        if 1 <= seconds <= 3600: params['duration'] = round(seconds)
        data = self.fetch(session, 'https://lrclib.net/api/get', params, cancelled)
        rows = [data] if isinstance(data, dict) else []
        if not rows:
            # Separate requests even on a fast local/network response.
            for _ in range(5):
                if cancelled(): raise SearchCancelled()
                time.sleep(.05)
            data = self.fetch(session, 'https://lrclib.net/api/search',
                              {key: value for key, value in params.items() if key in {'track_name', 'artist_name'}}, cancelled)
            rows = data if isinstance(data, list) else []
        rows = [row for row in rows if isinstance(row, dict) and compatible(track, row.get('trackName', ''), row.get('artistName', ''), row.get('duration', 0))]
        rows.sort(key=lambda row: (not bool(row.get('syncedLyrics')), abs(row.get('duration', 0) - seconds)))
        for row in rows:
            text = row.get('syncedLyrics') or row.get('plainLyrics') or ''
            if text and len(text) <= MAX_TEXT and parse_lyrics(text).lines:
                return {'text': text, 'source': 'LRCLIB', 'provider_id': str(row.get('id', ''))}
        return None
