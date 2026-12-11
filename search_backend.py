"""One isolated source search, with no UI imports or global package changes."""
import os
from datetime import datetime
from runtime_paths import resolve_path


def search_source(connection, source, keyword, settings, scratch):
    try:
        from musicdl import musicdl
        cookies = settings.get('cookies', {}).get(source, {})
        config = {
            'work_dir': scratch, 'max_retries': 1,
            'search_size_per_source': 3, 'search_size_per_page': 3,
            'default_search_cookies': cookies.get('search', '').strip(),
            'default_download_cookies': cookies.get('download', '').strip() or cookies.get('search', '').strip(),
        }
        client = musicdl.MusicClient(
            music_sources=[source], init_music_clients_cfg={source: config},
            requests_overrides={source: {'timeout': (2, 5)}}, clients_threadings={source: 3})
        songs = client.search(keyword=keyword).get(source, [])
        rows = [song.todict() if hasattr(song, 'todict') else dict(song) for song in songs]
        for row in rows:
            # Never point later downloads at the disposable search directory.
            row['work_dir'] = os.path.join(resolve_path(settings.get('work_dir', 'phone')), source,
                                          datetime.now().strftime('%Y-%m-%d-%H-%M-%S') + ' ' + keyword)
        headers = dict(client.music_clients[source].default_download_headers)
        connection.send(('result', rows, headers))
    except Exception as error:
        connection.send(('error', str(error)))
    finally:
        connection.close()
