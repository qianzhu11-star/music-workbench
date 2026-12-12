import tempfile
import unittest
from pathlib import Path
from ui_state import read_json, write_json, snapshot_results, song_key


class UIStateTests(unittest.TestCase):
    def test_urls_and_raw_credentials_are_not_in_snapshots(self):
        song = dict(source='MiguMusicClient', song_name='Song', singers='Singer', album='Album',
                    download_url='https://example.invalid/signed-secret', raw_data={'cookie':'secret'})
        snapshot = snapshot_results({'MiguMusicClient':[song]})
        self.assertNotIn('download_url', snapshot['MiguMusicClient'][0])
        self.assertNotIn('raw_data', snapshot['MiguMusicClient'][0])
        self.assertEqual(song_key(song), song_key(dict(song, download_url='changed')))

    def test_atomic_state_roundtrip_and_corrupt_fallback(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / 'state.json'
            value = {'checked':['a','b'], 'results':{}}
            write_json(path, value)
            self.assertEqual(read_json(path), value)
            self.assertEqual(len(list(Path(root).iterdir())), 1)
            path.write_text('not json', encoding='utf-8')
            self.assertEqual(read_json(path), {})


if __name__ == '__main__':
    unittest.main()
