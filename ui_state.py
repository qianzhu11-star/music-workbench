"""Local UI state. Search download URLs and credentials are never persisted."""
import json
import os
import uuid
from pathlib import Path

RESULT_FIELDS = ('source', 'song_name', 'singers', 'album', 'duration', 'file_size', 'ext', 'identifier')


def song_key(song):
    return json.dumps([str(song.get('source', '')), str(song.get('song_name', '')).casefold(),
                       str(song.get('singers', '')).casefold(), str(song.get('album', '')).casefold()], ensure_ascii=False)


def read_json(path, default=None):
    try:
        value = json.loads(Path(path).read_text(encoding='utf-8'))
        return value if isinstance(value, dict) else (default or {})
    except (OSError, ValueError):
        return default or {}


def write_json(path, value):
    path = Path(path)
    temporary = path.with_name(path.name + '.' + uuid.uuid4().hex + '.tmp')
    try:
        temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf-8')
        os.replace(temporary, path)
    finally:
        if temporary.exists(): temporary.unlink()


def snapshot_results(results):
    return {source: [{field: str(song.get(field, '')) for field in RESULT_FIELDS} for song in rows]
            for source, rows in results.items()}
