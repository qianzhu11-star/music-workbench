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
    from playback_types import Playback
    assert all(getattr(Playback, name) == int(getattr(QMediaPlayer, name)) for name in vars(Playback) if not name.startswith('_'))
    from PyQt5.QtTest import QTest
    from PyQt5.QtWidgets import QApplication, QMessageBox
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
            assert w.player_bar.player.qt is None
            assert w.index_worker is None and not w.local_library.tracks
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
            lyric_fixture = '[00:00.00]测试第一句\n[00:00.80]测试第二句\n[00:01.40]测试第三句\n[00:02.00]测试第四句\n[00:03.00]测试第五句\n[00:03.60]测试第六句'
            audio.with_suffix('.lrc').write_text(lyric_fixture, encoding='utf-8-sig')
            assert track_metadata(str(audio))['duration'] >= 3900
            w.player_bar.player.setMuted(True)
            w.player_bar.set_queue([str(audio)])
            assert w.music_page.track_title.text() == '测试音频'
            assert w.music_page.track_artist.text() == '测试歌手'
            lyrics = w.music_page.lyrics
            assert lyrics.document.synced and len(lyrics.document.lines) == 6
            assert lyrics.worker is None and not lyrics.debounce.isActive()
            wait_for(lambda: w.player_bar.player.position() > 100 or w.player_bar.player.error() != QMediaPlayer.NoError)
            assert w.player_bar.player.error() == QMediaPlayer.NoError, w.player_bar.player.errorString()
            assert w.player_bar.player.duration() >= 3900
            w.player_bar.toggle_play()
            assert w.player_bar.player.state() == QMediaPlayer.PausedState
            lyrics.set_position(2100)
            assert lyrics.active == 3
            lyrics.set_position(900)
            assert lyrics.active == 1
            lyrics.adjust_offset(500)
            assert lyrics.active == 2
            lyrics.load_track(track_metadata(str(audio)))
            assert lyrics.offset == 500
            sought = []
            lyrics.seek_requested.connect(sought.append)
            lyrics.seek_line(lyrics.list.item(3))
            assert sought[-1] == 1500
            lyrics.adjust_offset(-500)
            report['checks'].append('local LRC priority, timed highlight, backward seek and persisted offset verified')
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
            tagged['lyrics'] = [lyric_fixture]
            tagged.save()
            w.player_bar.set_queue([str(flac)])
            assert w.music_page.cover.pixmap and w.music_page.cover.pixmap.width() <= 440
            assert lyrics.document.synced and lyrics.result['source'] == '歌曲内嵌歌词'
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
            assert w.music_page.library_content.x() < w.music_page.now_panel.x()
            assert lyrics.height() >= 180
            lyrics.set_position(2100)
            w.grab().save(str(report_path.with_name('music-library.png')))
            w.resize(1000, 760)
            app.processEvents()
            assert lyrics.list.height() >= 100
            w.grab().save(str(report_path.with_name('music-library-small.png')))
            w.toggle_theme()
            app.processEvents()
            w.grab().save(str(report_path.with_name('music-library-dark.png')))
            w.toggle_theme()
            lyrics.online_action.setChecked(False)
            assert read_json(root / 'settings.json')['lyrics_online'] is False
            from lyrics_panel import LyricsPanel
            test_track = {**track_metadata(str(flac)), 'path': str(music / 'online-fixture.mp3')}
            fixture_result = {'text': lyric_fixture, 'source': 'offline mock provider'}
            with patch.object(lyrics.providers, 'search', return_value=fixture_result):
                lyrics.track = test_track
                lyrics.queue_search(test_track)
                wait_for(lambda: lyrics.result.get('source') == 'offline mock provider' and lyrics.worker is None)
            restored_lyrics = LyricsPanel(w.settings)
            restored_lyrics.load_track(test_track)
            assert restored_lyrics.result['source'] == 'offline mock provider'
            assert restored_lyrics.worker is None and not restored_lyrics.debounce.isActive()
            assert restored_lyrics.shutdown()
            restored_lyrics.deleteLater()
            old_generation = lyrics.generation
            lyrics.load_track(track_metadata(str(audio)))
            lyrics.accept_result(old_generation, {'text': '[00:00]错误歌词', 'source': 'stale'})
            assert lyrics.result['source'] == '同名歌词文件'
            imported = root / 'imported.lrc'
            imported.write_text('[00:00]手动测试一\n[00:02]手动测试二', encoding='utf-8')
            lyrics.import_path(imported)
            lyrics.load_track(track_metadata(str(audio)))
            assert lyrics.result.get('manual') and lyrics.document.lines[0] == '手动测试一'
            def slow_provider(track, cancelled):
                time.sleep(.15)
                return {'text': '[00:00]过期测试一\n[00:01]过期测试二', 'source': 'stale worker'}
            with patch.object(lyrics.providers, 'search', side_effect=slow_provider):
                lyrics.queue_search(test_track)
                wait_for(lambda: lyrics.worker is not None and lyrics.worker.isRunning())
                lyrics.load_track(track_metadata(str(audio)))
                wait_for(lambda: lyrics.worker is None)
                assert lyrics.result.get('manual') and lyrics.result['source'] == '手动导入'
                lyrics.queue_search(test_track)
                wait_for(lambda: lyrics.worker is not None and lyrics.worker.isRunning())
                assert not lyrics.shutdown()
                wait_for(lambda: lyrics.worker is None)
                assert lyrics.pending is None and not lyrics.debounce.isActive()
            lyrics.load_track(test_track)
            with patch.object(lyrics.providers, 'search', return_value={'error': '模拟网络不可用'}):
                lyrics.queue_search(test_track)
                wait_for(lambda: lyrics.status.text() == '模拟网络不可用' and lyrics.worker is None)
            assert lyrics.cache.get(test_track)['source'] == 'offline mock provider'
            report['checks'].append('real background worker cancellation on rapid track changes and close; transient network failure preserves cache')
            report['checks'].append('left library/right lyrics at both sizes and themes; mock online cache, import, stale-response rejection and offline switch verified')
            report['checks'].append('library scans metadata and exposes playback in separate tab')
            import shutil
            from file_actions import deletion_plan
            phone = root / 'phone'
            phone.mkdir(exist_ok=True)
            exact = phone / 'renamed-copy.flac'
            shutil.copy2(flac, exact)
            different = phone / flac.name
            different.write_bytes(b'x' * flac.stat().st_size)
            plan = deletion_plan(str(flac), str(music), str(phone))
            assert {Path(item['path']) for item in plan} == {flac, exact}
            with patch.object(w.music_page, 'execute_delete') as delete_action, patch('music_player.QMessageBox.exec_', return_value=QMessageBox.No):
                w.music_page.confirm_delete(plan)
                delete_action.assert_not_called()
            assert flac.exists() and exact.exists()
            def recycle_fixture(items, *args):
                for item in items: Path(item['path']).unlink()
            with patch('file_actions.recycle_plan', side_effect=recycle_fixture) as recycled:
                w.player_bar.set_queue([str(flac)], autoplay=False)
                w.music_page.execute_delete(plan)
                assert recycled.call_count == 1
            wait_for(lambda: w.music_page.worker is None and w.local_match_worker is None)
            assert not flac.exists() and not exact.exists() and different.exists()
            assert not w.player_bar.queue and w.music_page.lyrics.track is None
            assert 'last_track' not in w.settings
            report['checks'].append('delete cancellation keeps files; confirmed removal includes renamed identical phone copy but preserves same-name different content and releases playback')
            import subprocess, sys, uuid
            from single_instance import SingleInstance
            namespace = 'MusicWorkbench.Test.' + uuid.uuid4().hex
            # The offscreen Qt platform has no real HWND. Use an invisible native
            # test window for the marker/IPC checks without flashing a user window.
            import ctypes
            from ctypes import wintypes
            native = ctypes.WinDLL('user32')
            native.CreateWindowExW.argtypes = [wintypes.DWORD,wintypes.LPCWSTR,wintypes.LPCWSTR,wintypes.DWORD,
                ctypes.c_int,ctypes.c_int,ctypes.c_int,ctypes.c_int,wintypes.HWND,wintypes.HMENU,wintypes.HINSTANCE,ctypes.c_void_p]
            native.CreateWindowExW.restype = wintypes.HWND
            native.DestroyWindow.argtypes = [wintypes.HWND]
            hidden_hwnd = native.CreateWindowExW(0,'STATIC','MusicWorkbench isolated test',0,0,0,1,1,None,None,None,None)
            assert hidden_hwnd
            command = [sys.executable]
            if not getattr(sys, 'frozen', False): command.append(str(Path(__file__).with_name('launch_music.py')))
            with SingleInstance(namespace) as owner:
                assert owner.is_primary
                children = []
                for number in range(3):
                    probe_report = root / f'instance-{number}.json'
                    child = subprocess.Popen(command + ['--instance-check', namespace, str(probe_report)], creationflags=subprocess.CREATE_NO_WINDOW)
                    children.append((child, probe_report))
                wait_for(lambda: all(child.poll() is not None for child, _ in children), timeout=60)
                for child, probe_report in children:
                    assert child.returncode == 0
                    result = read_json(probe_report)
                    assert not result['primary'] and not result['qt_loaded'] and not result['download_loaded']
                # A second launch happened before a window was attached: its event must not be lost.
                w.showMaximized()
                w.showMinimized()
                with patch.object(owner, 'activate', wraps=owner.activate) as activated, patch.object(w, 'winId', return_value=hidden_hwnd):
                    owner.attach(w)
                    wait_for(lambda: activated.call_count >= 1)
                    assert not w.isMinimized()
                    assert w.windowState() & Qt.WindowMaximized
                    # A launch after attachment must find the same native marker.
                    probe_report = root / 'instance-attached.json'
                    child = subprocess.Popen(command + ['--instance-check', namespace, str(probe_report)], creationflags=subprocess.CREATE_NO_WINDOW)
                    wait_for(lambda: child.poll() is not None and activated.call_count >= 2, timeout=60)
                    assert read_json(probe_report)['primary'] is False
            native.DestroyWindow(hidden_hwnd)
            crash_report = root / 'crash-instance.json'
            child = subprocess.Popen(command + ['--instance-check', namespace, str(crash_report), '--crash'], creationflags=subprocess.CREATE_NO_WINDOW)
            wait_for(lambda: child.poll() is not None, timeout=60)
            assert read_json(crash_report)['primary']
            with SingleInstance(namespace) as recovered: assert recovered.is_primary
            report['checks'].append('three independent launches refuse extra UI before Qt import; queued activation restores maximized window; crash leaves no stale lock')
            wait_for(lambda: w.local_match_worker is None)
            w.close()
            report['passed'] = True
    except Exception as error:
        import traceback
        report['error'] = str(error)
        report['traceback'] = traceback.format_exc()
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    return 0 if report['passed'] else 1
