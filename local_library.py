"""Fast local-library duplicate detection for MusicdlGUI."""
import html
import hashlib
import os
import re
from collections import defaultdict
from runtime_paths import DEFAULT_LIBRARY_DIRS, resolve_path
from difflib import SequenceMatcher


AUDIO_EXTENSIONS = {'.mp3', '.wav', '.flac', '.m4a', '.ogg', '.ape', '.aac', '.wma'}


def normalize(value):
    value = html.unescape(str(value or '')).casefold()
    value = re.sub(r'\([^)]*(?:live|伴奏|remix|版)[^)]*\)', '', value, flags=re.I)
    return ''.join(ch for ch in value if ch.isalnum())


def filename_identity(path):
    """Match naming conventions without erasing live/DJ/remix/version labels."""
    stem = html.unescape(os.path.splitext(os.path.basename(path))[0]).casefold()
    stem = re.sub(r'\s*\(\d+\)$', '', stem)
    if ' - ' in stem:
        title, artist = stem.split(' - ', 1)
    elif '_' in stem:
        artist, title = stem.split('_', 1)
    elif '-' in stem:
        artist, title = stem.split('-', 1)
    else:
        return None
    compact = lambda text: ''.join(char for char in text if char.isalnum())
    artist, title = compact(artist), compact(title)
    return (artist, title) if artist and title else None


class LocalLibrary:
    def __init__(self, directories=None, auto_refresh=True):
        self.directories = tuple(resolve_path(path) for path in (directories or DEFAULT_LIBRARY_DIRS))
        self.tracks = []
        self.hash_cache = {}
        if auto_refresh: self.refresh()

    def refresh(self, cancelled=lambda: False):
        tracks = []
        seen_paths = set()
        for directory in self.directories:
            if not os.path.isdir(directory):
                continue
            for root, folders, files in os.walk(directory):
                if cancelled(): return len(self.tracks)
                folders[:] = [name for name in folders if not name.startswith('.') and name not in
                              {'backups', 'build', 'dist', 'logs', '_internal', '__pycache__', 'node_modules'}]
                for filename in files:
                    if cancelled(): return len(self.tracks)
                    if os.path.splitext(filename)[1].casefold() not in AUDIO_EXTENSIONS:
                        continue
                    path = os.path.join(root, filename)
                    path_key = os.path.normcase(path)
                    if path_key not in seen_paths:
                        tracks.append((normalize(os.path.splitext(filename)[0]), path))
                        seen_paths.add(path_key)
        self.tracks = tracks
        return len(tracks)

    def find(self, song_name, singers='', threshold=0.82):
        title = normalize(song_name)
        artist = normalize(singers)
        if not title:
            return None
        combined = title + artist
        best = None
        best_score = 0.0
        for local_name, path in self.tracks:
            # A title contained in a filename is the strongest useful signal. Singer
            # raises confidence, but is not required because old files are inconsistent.
            if title in local_name:
                score = 0.92
                if artist and artist in local_name:
                    score = 1.0
            else:
                score = max(
                    SequenceMatcher(None, title, local_name).ratio(),
                    SequenceMatcher(None, combined, local_name).ratio(),
                )
            if score > best_score:
                best_score, best = score, path
        return best if best_score >= threshold else None

    def search_keyword(self, keyword):
        words = [normalize(word) for word in str(keyword).split() if normalize(word)]
        if not words:
            return []
        return sorted([path for local_name, path in self.tracks if all(word in local_name for word in words)],
                      key=lambda path: os.path.basename(path).casefold())

    @staticmethod
    def is_inside(path, directory):
        path, directory = os.path.normcase(os.path.abspath(path)), os.path.normcase(os.path.abspath(directory))
        try:
            return os.path.commonpath([path, directory]) == directory
        except ValueError:
            return False

    def fingerprint(self, path, stat):
        key = (os.path.normcase(os.path.abspath(path)), stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns)
        if key not in self.hash_cache:
            digest = hashlib.sha256()
            with open(path, 'rb') as stream:
                for chunk in iter(lambda: stream.read(1024 * 1024), b''):
                    digest.update(chunk)
            after = os.stat(path)
            if (after.st_size, after.st_mtime_ns, after.st_ctime_ns) != (stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns):
                raise OSError('文件正在变化，请稍后刷新曲库')
            self.hash_cache[key] = digest.hexdigest()
        return self.hash_cache[key]

    def grouped_search(self, keyword, organized_directory, tracks=None):
        """Group byte-identical copies, preserving different recordings and encodings.

        Search names first, then compare files of the same size across all roots so
        a renamed organized copy is still recognized. Called in a background thread.
        """
        tracks = tuple(self.tracks if tracks is None else tracks)
        words = [normalize(word) for word in str(keyword).split() if normalize(word)]
        if not words:
            return []
        matches = {path for name, path in tracks if all(word in name for word in words)}
        by_size = defaultdict(list)
        for _, path in tracks:
            try:
                stat = os.stat(path)
            except OSError:
                continue
            by_size[stat.st_size].append((path, stat))
        groups = []
        for candidates in by_size.values():
            if not any(path in matches for path, _ in candidates):
                continue
            contents = defaultdict(list)
            for path, stat in candidates:
                # Singleton sizes cannot have identical copies; no disk read needed.
                key = self.fingerprint(path, stat) if len(candidates) > 1 else path
                contents[key].append(path)
            for paths in contents.values():
                if not any(path in matches for path in paths):
                    continue
                organized = [path for path in paths if self.is_inside(path, organized_directory)]
                inbox = [path for path in paths if path not in organized]
                paths = sorted(organized) + sorted(inbox)
                groups.append({'paths': paths, 'organized': bool(organized),
                               'retained': bool(organized and inbox),
                               'name': os.path.basename(paths[0]), 'size': os.path.getsize(paths[0])})
        # Same artist/title/version can have different tags or encoding. Present
        # together, but explicitly flag nonidentical data for review rather than
        # claiming that the inbox file was already organized.
        combined = {}
        for group in groups:
            identity = filename_identity(group['paths'][0])
            key = identity or ('content', tuple(group['paths']))
            if key not in combined:
                group['needs_review'] = False
                group['different_contents'] = False
                group['unarchived_content'] = not group['organized']
                combined[key] = group
            else:
                combined[key]['paths'].extend(group['paths'])
                combined[key]['different_contents'] = True
                combined[key]['unarchived_content'] |= not group['organized']
        for group in combined.values():
            group['paths'].sort(key=lambda path: (not self.is_inside(path, organized_directory), path.casefold()))
            group['organized'] = any(self.is_inside(path, organized_directory) for path in group['paths'])
            group['retained'] = group['organized'] and any(not self.is_inside(path, organized_directory) for path in group['paths'])
            group['name'] = os.path.basename(group['paths'][0])
            group['needs_review'] = group['different_contents'] and group['unarchived_content']
        return sorted(combined.values(), key=lambda group: (not group['organized'], group['name'].casefold()))
