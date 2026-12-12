"""Opt-in offline self-test for both source and packaged Windows builds."""
import json
import os
import tempfile
import time
import wave
from pathlib import Path
from unittest.mock import patch


def isolated_probe(connection, source, keyword, settings, scratch):
    connection.send(('result', [], {'user-agent': 'offline-self-test'}))
    connection.close()


def run_checks(report_path):
    os.environ['QT_QPA_PLATFORM'] = 'offscreen'
    from PyQt5.QtCore import Qt
    from PyQt5.QtGui import QFontDatabase
    from PyQt5.QtMultimedia import QMediaPlayer
    from PyQt5.QtTest import QTest
    from PyQt5.QtWidgets import QApplication
    import runtime_paths
    import logger
    import musicdlgui
    from ui_state import read_json, song_key
    from music_player import track_metadata
    report_path = Path(report_path).resolve()
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report = {'passed': False, 'checks': []}
    app = QApplication.instance() or QApplication([])
    font = Path(os.environ.get('WINDIR', 'C:/Windows')) / 'Fonts/msyh.ttc'
    if font.exists(): QFontDatabase.addApplicationFont(str(font))

    def wait_for(predicate, timeout=5):
        deadline = time.monotonic() + timeout
        while not predicate():
            app.processEvents()
            QTest.qWait(10)
            if time.monotonic() >= deadline: raise AssertionError('Qt condition timed out')
    try:
        with tempfile.TemporaryDirectory(prefix='music-workbench-check-', ignore_cleanup_errors=True) as temporary:
            root = Path(temporary)
            runtime_paths.APP_DIR = root
            musicdlgui.APP_DIR = root
            log_dir = report_path.parent / 'logs'
            log_dir.mkdir(exist_ok=True)
            logger.get_log_directory = lambda: str(log_dir)
            w = musicdlgui.MusicdlGUI()
            w.show()
            assert w.tabs.currentIndex() == 0 and w.tabs.tabText(0) == '我的音乐'
            assert w.navigation.button(0).isChecked() and w.tabs.tabBar().isHidden()
            assert not w.is_dark and w.settings['ui_style'] == 'zen'
            assert w.music_page.table.columnCount() == 3
            w.navigation.button(1).click()
            assert w.tabs.currentIndex() == 1
            w.navigation.button(0).click()
            w.toggle_theme()
            assert w.music_page.cover.dark
            assert read_json(root / 'settings.json')['is_dark']
            probe = musicdlgui.MusicdlGUI.__new__(musicdlgui.MusicdlGUI)
            probe.load_settings()
            assert probe.settings['is_dark']
            del probe
            w.toggle_theme()
            report['checks'].append('zen home, top navigation, compact library and light/dark cover verified')
            from PyQt5.QtWidgets import QPushButton
            assert all('foobar' not in button.text().lower() for button in w.findChildren(QPushButton))
            w.check_boxes[1].setChecked(False)
            w.search_limit.setCurrentIndex(1)
            saved = read_json(root / 'settings.json')
            assert 'KuwoMusicClient' not in saved['selected_sources']
            assert saved['search_timeout'] == 30
            report['checks'].append('source and timeout preferences saved without closing or searching')
            song = dict(source='MiguMusicClient', song_name='测试歌曲', singers='测试歌手', album='示例专辑',
                        file_size='8 MB', duration='03:20', ext='mp3', download_url='https://invalid.test/temporary-secret-url')
            other = dict(song, song_name='另一首歌')
            w.results_keyword = '测试歌曲'
            w.display_search_results({'MiguMusicClient': [song, other]})
            w.results_table.item(0, 0).setCheckState(Qt.Checked)
            QTest.qWait(220)
            saved_session = read_json(root / 'ui-state.json')
            assert saved_session['checked'] == [song_key(song)]
            assert 'download_url' not in json.dumps(saved_session)
            assert 'temporary-secret-url' not in json.dumps(saved_session)
            wait_for(lambda: w.music_page.worker is None and w.local_match_worker is None)
            w.close()
            w = musicdlgui.MusicdlGUI()
            w.show()
            assert w.tabs.currentIndex() == 0
            w.tabs.setCurrentIndex(1)
            assert not w.check_boxes[1].isChecked()
            assert w.results_restored and w.checked_keys() == {song_key(song)}
            with patch.object(w, 'search') as refresh:
                w.download_selected()
                assert refresh.call_args.kwargs['wanted_keys'] == {song_key(song)}
            w.pending_batch_download = False
            report['checks'].append('result checks restored; persisted URLs excluded; download requests fresh links')
            import workers
            search_worker = workers.SearchWorker(['FixtureSource'], 'fixture', {'search_timeout': 3})
            completed = []
            search_worker.finished_sig.connect(lambda source, rows: completed.append(source))
            with patch.object(workers, 'search_source', isolated_probe):
                search_worker.start()
                wait_for(lambda: not search_worker.isRunning(), timeout=6)
                app.processEvents()
            assert completed == ['FixtureSource']
            report['checks'].append('isolated source-search process spawned and returned successfully')
            wait_for(lambda: w.local_match_worker is None and w.music_page.worker is None)
            w.lineedit_keyword.setText('测试歌曲')
            wait_for(lambda: not w.local_timer.isActive() and w.local_match_worker is None)
            paths = [str(root / 'music' / '测试歌手-测试歌曲.mp3')]
            groups = [{'name': f'测试歌手-测试歌曲 {i}.mp3', 'paths': paths,
                       'needs_review': False, 'organized': True, 'retained': True} for i in range(6)]
            w.display_local_groups('测试歌曲', groups, '')
            assert not w.local_details.isVisible()
            w.resize(1100, 880)
            app.processEvents()
            assert w.results_table.height() >= 250, str(w.results_table.height())
            w.grab().save(str(report_path.with_name('downloads-layout.png')))
            w.resize(1000, 760)
            app.processEvents()
            assert w.results_table.height() >= 150
            w.local_toggle.setChecked(True)
            app.processEvents()
            assert w.results_table.height() >= 150
            w.local_toggle.setChecked(False)
            report['checks'].append('local matches collapsed by default; results remain usable at 1100x880 and 1000x760')
            music = root / 'music'
            music.mkdir()
            audio = music / '测试歌手-测试音频.wav'
            with wave.open(str(audio), 'wb') as stream:
                stream.setnchannels(1)
                stream.setsampwidth(2)
                stream.setframerate(44100)
                stream.writeframes(b'\0\0' * 44100 * 4)
            assert track_metadata(str(audio))['duration'] >= 3900
            w.player_bar.player.setMuted(True)
            w.player_bar.set_queue([str(audio)])
            assert w.music_page.track_title.text() == '测试音频'
            assert w.music_page.track_artist.text() == '测试歌手'
            wait_for(lambda: w.player_bar.player.position() > 100 or w.player_bar.player.error() != QMediaPlayer.NoError)
            assert w.player_bar.player.error() == QMediaPlayer.NoError, w.player_bar.player.errorString()
            assert w.player_bar.player.duration() >= 3900
            w.player_bar.toggle_play()
            assert w.player_bar.player.state() == QMediaPlayer.PausedState
            import av
            from fractions import Fraction
            flac = music / '测试歌手-无损测试.flac'
            with av.open(str(flac), 'w') as output:
                stream = output.add_stream('flac', rate=44100)
                stream.layout = 'mono'
                for second in range(4):
                    frame = av.AudioFrame(format='s16', layout='mono', samples=44100)
                    frame.sample_rate = 44100
                    frame.pts = second * 44100
                    frame.time_base = Fraction(1, 44100)
                    frame.planes[0].update(b'\0' * frame.planes[0].buffer_size)
                    for packet in stream.encode(frame): output.mux(packet)
                for packet in stream.encode(None): output.mux(packet)
            from PyQt5.QtCore import QBuffer, QIODevice
            from PyQt5.QtGui import QImage, QColor
            from mutagen.flac import FLAC, Picture
            cover_image = QImage(800, 800, QImage.Format_RGB32)
            cover_image.fill(QColor('#dce7dc'))
            cover_buffer = QBuffer()
            cover_buffer.open(QIODevice.WriteOnly)
            cover_image.save(cover_buffer, 'PNG')
            picture = Picture()
            picture.type, picture.mime, picture.data = 3, 'image/png', bytes(cover_buffer.data())
            tagged = FLAC(str(flac))
            tagged.add_picture(picture)
            tagged.save()
            w.player_bar.set_queue([str(flac)])
            assert w.music_page.cover.pixmap and w.music_page.cover.pixmap.width() <= 440
            report['checks'].append('current-track embedded art decoded at bounded size without library cover scanning')
            wait_for(lambda: w.player_bar.player.position() > 100 or w.player_bar.player.error() != QMediaPlayer.NoError)
            assert w.player_bar.player.error() == QMediaPlayer.NoError, w.player_bar.player.errorString()
            assert w.player_bar.player.duration() >= 3900
            w.player_bar.toggle_play()
            report['checks'].append('real FLAC playback including bundled PCM codec fallback verified')
            w.player_bar.volume.setValue(31)
            assert read_json(root / 'settings.json')['player_volume'] == 31
            report['checks'].append('real muted WAV decoded and played; pause and persisted volume verified')
            w.music_page.refresh()
            wait_for(lambda: w.music_page.worker is None)
            assert w.music_page.table.rowCount() == 2
            w.tabs.setCurrentIndex(0)
            w.resize(1100, 880)
            app.processEvents()
            w.grab().save(str(report_path.with_name('music-library.png')))
            report['checks'].append('library scans metadata and exposes playback in separate tab')
            wait_for(lambda: w.local_match_worker is None)
            w.close()
            report['passed'] = True
    except Exception as error:
        import traceback
        report['error'] = str(error)
        report['traceback'] = traceback.format_exc()
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    return 0 if report['passed'] else 1
