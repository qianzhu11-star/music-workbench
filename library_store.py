"""Name downloads once and publish an independent, verified library copy."""
import hashlib
import html
import os
import re
import shutil
import uuid
from pathlib import Path
from pathvalidate import sanitize_filename


def download_filename(song):
    clean = lambda value: re.sub(r'\s+', ' ', html.unescape(str(value or ''))).strip()
    artist = clean(song.get('singers')) or '未知歌手'
    title = clean(song.get('song_name')) or '未命名歌曲'
    stem = sanitize_filename(f'{artist}-{title}', platform='Windows', replacement_text='_').strip(' .')
    ext = re.sub(r'[^a-z0-9]', '', str(song.get('ext', 'mp3')).lower()) or 'mp3'
    return f'{stem[:180]}.{ext}'


def digest(path):
    result = hashlib.sha256()
    with open(path, 'rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            result.update(chunk)
    return result.hexdigest()


def archive_copy(source, directory, filename=None):
    """Return (library path, created); never rename/delete the download or overwrite music.

    Byte-identical library files are reused even when their names differ. Same-name
    different recordings receive a numbered filename. Designed for Windows.
    """
    source = Path(source).resolve()
    directory = Path(directory).resolve()
    directory.mkdir(parents=True, exist_ok=True)
    filename = sanitize_filename(filename or source.name, platform='Windows', replacement_text='_')
    size = source.stat().st_size
    if not size:
        raise ValueError('下载文件为空，未创建曲库副本')
    source_hash = digest(source)
    for existing in directory.iterdir():
        if existing.is_file() and existing.suffix.casefold() in {'.mp3', '.flac', '.wav', '.m4a', '.ape', '.aac', '.ogg', '.wma'}:
            if existing.stat().st_size == size and digest(existing) == source_hash:
                return str(existing), False
    temporary = directory / ('.copy-' + uuid.uuid4().hex + '.part')
    try:
        shutil.copyfile(source, temporary)
        if digest(temporary) != source_hash:
            raise OSError('曲库副本校验失败，下载原文件已保留')
        number = 1
        while True:
            name = Path(filename)
            candidate = directory / (filename if number == 1 else f'{name.stem} ({number}){name.suffix}')
            if candidate.exists():
                if candidate.is_file() and candidate.stat().st_size == size and digest(candidate) == source_hash:
                    return str(candidate), False
                number += 1
                continue
            try:
                # Windows rename does not overwrite an existing destination.
                os.rename(temporary, candidate)
                return str(candidate), True
            except FileExistsError:
                number += 1
    finally:
        if temporary.exists():
            temporary.unlink()
