import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, MagicMock, patch

from lyrics import (parse_lyrics, decode_lyrics, local_lyrics, LyricCache,
                    compatible, LyricProviders, SearchCancelled, MAX_TEXT)


class LyricTests(unittest.TestCase):
    def test_timestamps_repeat_translation_offset_and_seek(self):
        document = parse_lyrics('\ufeff[ar:fixture]\n[offset:100]\n[00:01.2][00:03.456]测试甲\n[00:01.20]test A\n[01:02:03.004]测试乙')
        self.assertTrue(document.synced)
        self.assertEqual(document.times, [1100, 3356, 3722904])
        self.assertIn('测试甲', document.lines[0])
        self.assertIn('test A', document.lines[0])
        self.assertEqual(document.index_at(1099), -1)
        self.assertEqual(document.index_at(1100), 0)
        self.assertEqual(document.index_at(3356), 1)
        self.assertEqual(document.index_at(3000, 500), 1)
        self.assertEqual(document.index_at(0), -1)

    def test_plain_and_supported_encodings(self):
        for encoding in ('utf-8-sig', 'utf-16', 'gb18030'):
            text = decode_lyrics('测试甲\n测试乙'.encode(encoding))
            document = parse_lyrics(text)
            self.assertFalse(document.synced)
            self.assertEqual(document.lines, ['测试甲', '测试乙'])
            self.assertEqual(document.index_at(99999), -1)
        with self.assertRaises(ValueError): decode_lyrics(b'a' * (MAX_TEXT + 1))

    def test_same_name_sidecar_precedes_embedded_and_no_audio_writes(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / 'Artist-Title.mp3'
            path.write_bytes(b'fixture')
            path.with_suffix('.lrc').write_text('[00:01]测试甲', encoding='utf-8')
            with patch('lyrics.AudioFile') as tag:
                self.assertEqual(local_lyrics(str(path))['source'], '同名歌词文件')
                tag.assert_not_called()
            self.assertEqual(path.read_bytes(), b'fixture')

    def test_cache_restart_fingerprint_negative_ttl_and_offsets(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            song = root / 'fixture.wav'
            song.write_bytes(b'first')
            track = {'path': str(song)}
            cache = LyricCache(root / 'cache')
            cache.save(track, {'text': '[00:01]测试甲', 'manual': True, 'offset_ms': 500})
            self.assertEqual(LyricCache(root / 'cache').get(track)['offset_ms'], 500)
            song.write_bytes(b'newer contents')
            self.assertEqual(cache.get(track), {})
            cache.save(track, {'missing': True})
            self.assertTrue(cache.get(track)['missing'])
            with patch('lyrics.time.time', return_value=time.time() + 3700): self.assertEqual(cache.get(track), {})

    def test_versions_artist_duration_reject_wrong_matches(self):
        track = {'title': '最后我们没在一起', 'artist': '白小白', 'duration': 199000}
        self.assertTrue(compatible(track, track['title'], track['artist'], 201))
        self.assertFalse(compatible(track, track['title'] + ' (DJ Mix)', track['artist'], 199))
        self.assertFalse(compatible({**track, 'title': track['title'] + ' (DJ Mix)'}, track['title'], track['artist'], 199))
        self.assertFalse(compatible(track, track['title'], '其他歌手', 199))
        self.assertFalse(compatible(track, track['title'], track['artist'], 220))
        self.assertFalse(compatible({**track, 'artist': '', 'duration': 0}, track['title'], 'any', 0))

    def test_rate_limit_and_cancellation(self):
        providers = LyricProviders()
        session = MagicMock()
        response = session.get.return_value.__enter__.return_value
        response.status_code = 429
        response.headers = {'Retry-After': '120'}
        self.assertIsNone(providers.fetch(session, 'https://lrclib.net/api/get', {}, lambda: False))
        self.assertGreater(providers.cooldowns['lrclib.net'], time.time() + 119)
        self.assertIsNone(providers.fetch(session, 'https://lrclib.net/api/get', {}, lambda: False))
        self.assertEqual(session.get.call_count, 1)
        with self.assertRaises(SearchCancelled): providers.fetch(session, 'https://lrclib.net/api/get', {}, lambda: True)

    def test_netease_selection_ignores_first_wrong_result(self):
        providers = LyricProviders()
        track = {'title': '测试歌曲', 'artist': '测试歌手', 'duration': 180000}
        providers.fetch = Mock(side_effect=[{'result': {'songs': [
            {'id': 1, 'name': '测试歌曲 (DJ)', 'artists': [{'name': '测试歌手'}], 'duration': 180000},
            {'id': 2, 'name': '测试歌曲', 'artists': [{'name': '测试歌手'}], 'duration': 180500}]}},
            {'lrc': {'lyric': '[00:01]测试甲\n[00:02]测试乙'}}])
        result = providers.netease(Mock(), track, lambda: False)
        self.assertEqual(result['provider_id'], '2')
        self.assertEqual(providers.fetch.call_args.args[2]['id'], 2)


if __name__ == '__main__': unittest.main()
