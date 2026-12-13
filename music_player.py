"""Integrated local library and playback."""
import os
import random
from pathlib import Path

from PyQt5.QtCore import Qt, QThread, QTimer, pyqtSignal
from playback_types import Playback as QMediaPlayer
from PyQt5.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
                             QLineEdit, QSlider, QComboBox, QTableWidget, QTableWidgetItem,
                             QHeaderView, QAbstractItemView, QSizePolicy, QSplitter, QMenu, QMessageBox)
from mutagen import File as AudioFile
from components import SortableTableWidgetItem
from local_library import AUDIO_EXTENSIONS, normalize
from runtime_paths import resolve_path, portable_path
from audio_engine import AudioEngine
from ui_state import read_json, write_json
from album_art import AlbumArt
from lyrics_panel import LyricsPanel


def clock_text(milliseconds):
    seconds = max(0, int(milliseconds // 1000))
    return f'{seconds // 60}:{seconds % 60:02d}'


def track_metadata(path):
    stem = Path(path).stem
    if '_' in stem:
        artist, title = stem.split('_', 1)
    elif ' - ' in stem:
        title, artist = stem.rsplit(' - ', 1)
    elif '-' in stem:
        artist, title = stem.split('-', 1)
    else:
        artist, title = '', stem
    duration = 0
    album = ''
    try:
        audio = AudioFile(path, easy=True)
        if audio is not None:
            title = (audio.get('title') or [title])[0]
            artist = ' / '.join(audio.get('artist') or [artist])
            album = (audio.get('album') or [''])[0]
            duration = int(audio.info.length * 1000)
    except Exception:
        pass
    return {'path': str(path), 'title': title.strip('_ '), 'artist': artist.strip('_ '),
            'duration': duration, 'album': album, 'format': Path(path).suffix[1:].upper()}


class LibraryScan(QThread):
    ready = pyqtSignal(list)
    cache_ready = pyqtSignal(dict)
    failed = pyqtSignal(str)

    def __init__(self, directory, cache=None):
        super().__init__()
        self.directory = directory
        self.cache = cache or {}

    def run(self):
        try:
            tracks = []
            updated_cache = {}
            for root, directories, files in os.walk(self.directory):
                directories[:] = [name for name in directories if not name.startswith('.') and name not in {'backups', 'build', 'dist', 'logs'}]
                for filename in files:
                    if self.isInterruptionRequested(): return
                    if Path(filename).suffix.lower() in AUDIO_EXTENSIONS:
                        path = os.path.join(root, filename)
                        try:
                            stat = os.stat(path)
                        except OSError:
                            continue
                        signature = [stat.st_mtime_ns, stat.st_size]
                        previous = self.cache.get(path, {})
                        track = previous['track'] if previous.get('signature') == signature else track_metadata(path)
                        tracks.append(track)
                        updated_cache[path] = {'signature': signature, 'track': track}
            self.cache_ready.emit(updated_cache)
            self.ready.emit(sorted(tracks, key=lambda row: (row['artist'].casefold(), row['title'].casefold())))
        except Exception as error:
            self.failed.emit(str(error))


class PlayerBar(QWidget):
    preferences_changed = pyqtSignal()
    track_changed = pyqtSignal(str)

    def __init__(self, settings, parent=None):
        super().__init__(parent)
        self.settings = settings
        self.queue = []
        self.index = -1
        self.resume_position = 0
        self.pending_media = None
        self.setObjectName('playerBar')
        self.setMaximumHeight(112)
        self.player = AudioEngine(self)
        self.player.setNotifyInterval(500)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(12, 8, 12, 8)
        outer.setSpacing(5)
        top = QHBoxLayout()
        self.now_playing = QLabel('尚未播放 · 到“我的音乐”双击一首歌')
        self.now_playing.setMinimumWidth(150)
        self.now_playing.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        top.addWidget(self.now_playing, 1)
        self.mode = QComboBox()
        self.mode.addItems(['顺序播放', '单曲循环', '随机播放'])
        self.mode.setCurrentIndex(max(0, min(int(settings.get('play_mode', 0)), 2)))
        top.addWidget(self.mode)
        outer.addLayout(top)
        row = QHBoxLayout()
        self.previous_button = QPushButton('上一首')
        self.play_button = QPushButton('播放')
        self.next_button = QPushButton('下一首')
        self.stop_button = QPushButton('停止')
        for button in (self.previous_button, self.play_button, self.next_button, self.stop_button):
            button.setFixedWidth(70)
            row.addWidget(button)
        self.position = QSlider(Qt.Horizontal)
        self.position.setRange(0, 0)
        self.position.setToolTip('拖动跳转播放位置')
        row.addWidget(self.position, 1)
        self.time_label = QLabel('0:00 / 0:00')
        self.time_label.setMinimumWidth(90)
        row.addWidget(self.time_label)
        row.addWidget(QLabel('音量'))
        self.volume = QSlider(Qt.Horizontal)
        self.volume.setRange(0, 100)
        self.volume.setValue(max(0, min(int(settings.get('player_volume', 60)), 100)))
        self.volume.setMaximumWidth(100)
        row.addWidget(self.volume)
        outer.addLayout(row)
        self.previous_button.clicked.connect(lambda: self.advance(-1))
        self.next_button.clicked.connect(lambda: self.advance(1))
        self.stop_button.clicked.connect(self.player.stop)
        self.play_button.clicked.connect(self.toggle_play)
        self.position.sliderReleased.connect(lambda: self.player.setPosition(self.position.value()))
        self.volume.valueChanged.connect(self.set_volume)
        self.mode.currentIndexChanged.connect(self.save_mode)
        self.player.positionChanged.connect(self.update_position)
        self.player.durationChanged.connect(lambda duration: self.position.setRange(0, max(0, int(duration))))
        self.player.stateChanged.connect(lambda state: self.play_button.setText('暂停' if state == QMediaPlayer.PlayingState else '播放'))
        self.player.mediaStatusChanged.connect(self.media_status)
        self.player.errorOccurred.connect(self.playback_error)
        self.player.setVolume(self.volume.value())
        last = settings.get('last_track')
        if last:
            self.resume_position = int(settings.get('last_position', 0))
            path = resolve_path(last)
            self.queue, self.index, self.pending_media = [path], 0, path
            self.now_playing.setText(Path(path).stem)
            self.now_playing.setToolTip(path)

    def set_queue(self, paths, index=0, autoplay=True):
        paths = [os.path.abspath(path) for path in paths if os.path.isfile(path)]
        if not paths: return
        self.queue = paths
        self.index = max(0, min(index, len(paths) - 1))
        path = self.queue[self.index]
        self.now_playing.setText(Path(path).stem)
        self.now_playing.setToolTip(path)
        self.pending_media = path
        if autoplay:
            self.player.set_path(path)
            self.pending_media = None
        self.settings['last_track'] = portable_path(path)
        self.track_changed.emit(path)
        if autoplay:
            self.resume_position = 0
            self.player.play()
        self.preferences_changed.emit()

    def toggle_play(self):
        if self.player.state() == QMediaPlayer.PlayingState:
            self.player.pause()
        elif self.queue:
            if self.pending_media:
                self.player.set_path(self.pending_media)
                self.pending_media = None
            self.player.play()
        else:
            self.now_playing.setText('到“我的音乐”双击歌曲开始播放')

    def advance(self, direction=1):
        if not self.queue: return
        index = random.randrange(len(self.queue)) if self.mode.currentIndex() == 2 else (self.index + direction) % len(self.queue)
        self.set_queue(self.queue, index)

    def media_status(self, status):
        if status == QMediaPlayer.LoadedMedia and self.resume_position:
            self.player.setPosition(self.resume_position)
            self.resume_position = 0
        elif status == QMediaPlayer.EndOfMedia:
            if self.mode.currentIndex() == 1:
                self.player.setPosition(0)
                self.player.play()
            elif self.mode.currentIndex() == 2 or self.index + 1 < len(self.queue):
                self.advance(1)

    def playback_error(self, error):
        if error:
            self.now_playing.setText('此文件播放失败 · 请检查文件是否完整')
            self.now_playing.setToolTip(self.player.errorString())

    def update_position(self, position):
        if not self.position.isSliderDown(): self.position.setValue(int(position))
        self.time_label.setText(f'{clock_text(position)} / {clock_text(self.player.duration())}')

    def set_volume(self, value):
        self.player.setVolume(value)
        self.settings['player_volume'] = value
        self.preferences_changed.emit()

    def save_mode(self, value):
        self.settings['play_mode'] = value
        self.preferences_changed.emit()

    def save_playback(self):
        if self.queue:
            self.settings['last_track'] = portable_path(self.queue[self.index])
            self.settings['last_position'] = self.resume_position if self.pending_media else self.player.position()

    def forget_paths(self, paths):
        removed = {os.path.normcase(os.path.abspath(path)) for path in paths}
        current = self.queue[self.index] if self.queue and self.index >= 0 else None
        if current and os.path.normcase(current) in removed:
            self.player.set_path('')
            self.queue, self.index, self.pending_media = [], -1, None
            self.resume_position = 0
            self.now_playing.setText('歌曲已删除 · 双击其他歌曲继续聆听')
            self.settings.pop('last_track', None)
            self.settings.pop('last_position', None)
            self.track_changed.emit('')
        else:
            self.queue = [path for path in self.queue if os.path.normcase(path) not in removed]
            if current and current in self.queue: self.index = self.queue.index(current)
        self.preferences_changed.emit()


class MusicLibraryPage(QWidget):
    files_removed = pyqtSignal()
    def __init__(self, player, directory, parent=None):
        super().__init__(parent)
        self.player_bar = player
        self.directory = directory
        self.tracks = []
        self.worker = None
        self.delete_worker = None
        self.closing = False
        self.needs_refresh = False
        self.cache_file = Path(resolve_path('library-cache.json'))
        self.cache = read_json(self.cache_file)
        self.setObjectName('musicHome')
        outer = QHBoxLayout(self)
        outer.setContentsMargins(12, 25, 12, 12)
        outer.setSpacing(0)
        self.splitter = QSplitter(Qt.Horizontal)
        self.splitter.setChildrenCollapsible(False)
        self.splitter.setOpaqueResize(False)
        self.splitter.setHandleWidth(14)
        outer.addWidget(self.splitter)
        self.now_panel = QWidget()
        self.now_panel.setObjectName('listeningPanel')
        self.now_panel.setMinimumWidth(270)
        self.now_panel.setMaximumWidth(420)
        panel = QVBoxLayout(self.now_panel)
        panel.setContentsMargins(20, 0, 0, 0)
        panel.setSpacing(6)
        self.cover = AlbumArt()
        self.cover.setFixedSize(190, 190)
        panel.addWidget(self.cover, 0, Qt.AlignHCenter)
        self.playback_label = QLabel('尚未播放')
        self.playback_label.setObjectName('eyebrow')
        self.playback_label.setAlignment(Qt.AlignCenter)
        panel.addWidget(self.playback_label)
        self.track_title = QLabel('从一首歌开始')
        self.track_title.setObjectName('trackTitle')
        self.track_title.setWordWrap(True)
        self.track_title.setMaximumHeight(56)
        self.track_title.setAlignment(Qt.AlignCenter)
        panel.addWidget(self.track_title)
        self.track_artist = QLabel('双击左侧歌曲，即可聆听')
        self.track_artist.setObjectName('secondaryLabel')
        self.track_artist.setWordWrap(True)
        self.track_artist.setAlignment(Qt.AlignCenter)
        panel.addWidget(self.track_artist)
        self.track_details = QLabel('本地曲库 · 顺序播放')
        self.track_details.setObjectName('secondaryLabel')
        self.track_details.setWordWrap(True)
        self.track_details.setAlignment(Qt.AlignCenter)
        panel.addWidget(self.track_details)
        self.lyrics = LyricsPanel(player.settings)
        self.lyrics.preferences_changed.connect(player.preferences_changed.emit)
        self.lyrics.seek_requested.connect(player.player.setPosition)
        player.player.positionChanged.connect(self.lyrics.set_position)
        panel.addSpacing(8)
        panel.addWidget(self.lyrics, 1)
        content = QWidget()
        self.library_content = content
        content.setMinimumWidth(420)
        layout = QVBoxLayout(content)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(14)
        self.splitter.addWidget(content)
        self.splitter.addWidget(self.now_panel)
        sidebar_width = max(270, min(420, int(player.settings.get('listening_width', 320))))
        self.splitter.setSizes([740, sidebar_width])
        self.splitter.setStretchFactor(0, 1)
        self.splitter.setStretchFactor(1, 0)
        self.splitter.splitterMoved.connect(self.save_splitter)
        heading = QHBoxLayout()
        title = QLabel('我的音乐')
        title.setObjectName('pageTitle')
        heading.addWidget(title)
        heading.addStretch()
        self.refresh_button = QPushButton('刷新曲库')
        self.refresh_button.setObjectName('quietButton')
        heading.addWidget(self.refresh_button)
        self.library_play_button = QPushButton('播放选中')
        self.library_play_button.setObjectName('primaryButton')
        self.library_play_button.clicked.connect(self.play_selected)
        heading.addWidget(self.library_play_button)
        layout.addLayout(heading)
        toolbar = QHBoxLayout()
        self.filter = QLineEdit()
        self.filter.setPlaceholderText('在曲库里寻找歌名、歌手…')
        self.filter.setClearButtonEnabled(True)
        toolbar.addWidget(self.filter, 1)
        layout.addLayout(toolbar)
        self.summary = QLabel('曲库正在加载…')
        self.summary.setObjectName('secondaryLabel')
        layout.addWidget(self.summary)
        self.table = QTableWidget(0, 3)
        self.table.setObjectName('libraryTable')
        self.table.setHorizontalHeaderLabels(['歌名', '歌手', '时长'])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Fixed)
        self.table.setColumnWidth(2, 72)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(46)
        self.table.setAlternatingRowColors(False)
        self.table.setShowGrid(False)
        self.table.setSortingEnabled(True)
        self.table.cellDoubleClicked.connect(lambda row, column: self.play_selected())
        self.table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self.library_menu)
        layout.addWidget(self.table, 1)
        self.filter.textChanged.connect(self.populate)
        self.refresh_button.clicked.connect(self.refresh)
        player.track_changed.connect(self.show_track)
        player.player.stateChanged.connect(self.show_play_state)
        self.startup_timer = QTimer(self)
        self.startup_timer.setSingleShot(True)
        self.startup_timer.timeout.connect(self.initial_refresh)
        self.startup_timer.start(350)
        if self.cache:
            self.accept_tracks([item['track'] for item in self.cache.values() if isinstance(item, dict) and 'track' in item])
        if player.queue:
            path = player.queue[player.index]
            track = self.cache.get(path, {}).get('track')
            if track:
                self.track_title.setText(track['title'])
                self.track_artist.setText(track['artist'] or '未知歌手')
                self.track_details.setText(f'{track["format"]} · {clock_text(track["duration"])}')

    def initial_refresh(self):
        self.refresh()
        if self.player_bar.pending_media:
            self.show_track(self.player_bar.pending_media, allow_online=False)

    def set_dark(self, dark):
        self.cover.dark = dark
        self.cover.update()
        self.lyrics.set_dark(dark)

    def save_splitter(self, *_):
        self.player_bar.settings['listening_width'] = self.splitter.sizes()[1]
        self.player_bar.preferences_changed.emit()

    def show_play_state(self, state):
        self.playback_label.setText({QMediaPlayer.PlayingState: '正在聆听', QMediaPlayer.PausedState: '已暂停'}.get(state, '待播放'))
        if state == QMediaPlayer.PlayingState and self.lyrics.track and not self.lyrics.document.lines and self.lyrics.online_action.isChecked():
            self.lyrics.load_track(self.lyrics.track)

    def show_track(self, path, allow_online=True):
        if not path:
            self.track_title.setText('从一首歌开始')
            self.track_artist.setText('双击左侧歌曲，即可聆听')
            self.track_details.setText('本地曲库')
            self.cover.set_track('', '音乐')
            self.lyrics.clear_track()
            return
        track = self.cache.get(path, {}).get('track') or track_metadata(path)
        self.track_title.setText(track['title'])
        self.track_artist.setText(track['artist'] or '未知歌手')
        self.track_details.setText(f'{track["format"]} · {clock_text(track["duration"])}')
        self.cover.set_track(path, track['title'])
        self.track_title.setToolTip(path)
        self.show_play_state(self.player_bar.player.state())
        self.lyrics.load_track(track, allow_online=allow_online)

    def refresh(self):
        self.startup_timer.stop()
        if self.worker is not None:
            self.needs_refresh = True
            return
        self.refresh_button.setEnabled(False)
        self.worker = LibraryScan(self.directory, self.cache)
        self.worker.cache_ready.connect(self.update_cache)
        self.worker.ready.connect(self.accept_tracks)
        self.worker.failed.connect(lambda error: self.summary.setText(f'曲库读取失败：{error}'))
        self.worker.finished.connect(self.scan_finished)
        self.worker.start()

    def update_cache(self, cache):
        if cache != self.cache:
            self.cache = cache
            try:
                write_json(self.cache_file, cache)
            except OSError:
                pass

    def scan_finished(self):
        self.worker = None
        self.refresh_button.setEnabled(True)
        if self.needs_refresh:
            self.needs_refresh = False
            self.refresh()

    def accept_tracks(self, tracks):
        self.tracks = tracks
        self.populate()

    def populate(self):
        query = normalize(self.filter.text())
        rows = [track for track in self.tracks if not query or query in normalize(track['title'] + track['artist'])]
        self.table.setSortingEnabled(False)
        self.table.setRowCount(len(rows))
        for index, track in enumerate(rows):
            for column, key in enumerate(('title', 'artist', 'duration')):
                value = track[key]
                item = SortableTableWidgetItem(clock_text(value) if key == 'duration' else str(value), value)
                item.setData(Qt.UserRole, track['path'])
                item.setToolTip(track['format'] + ' · ' + track['path'])
                self.table.setItem(index, column, item)
        self.table.setSortingEnabled(True)
        self.summary.setText(f'{len(rows)} 首音乐' if len(rows) == len(self.tracks) else f'找到 {len(rows)} 首 · 曲库共 {len(self.tracks)} 首')
        self.library_play_button.setEnabled(bool(rows))

    def play_selected(self):
        row = self.table.currentRow()
        if row < 0 and self.table.rowCount(): row = 0
        if row < 0: return
        paths = [self.table.item(index, 0).data(Qt.UserRole) for index in range(self.table.rowCount())]
        self.player_bar.set_queue(paths, row)

    def library_menu(self, position):
        item = self.table.itemAt(position)
        if not item: return
        self.table.selectRow(item.row())
        menu = QMenu(self)
        menu.addAction('播放这首', self.play_selected)
        delete = menu.addAction('删除歌曲（含手机副本，移到回收站）', self.prepare_delete)
        delete.setEnabled(self.delete_worker is None)
        menu.exec_(self.table.viewport().mapToGlobal(position))

    def prepare_delete(self):
        if self.delete_worker: return
        row = self.table.currentRow()
        if row < 0: return
        from file_actions import DeletePlanWorker
        path = self.table.item(row, 0).data(Qt.UserRole)
        self.summary.setText('正在检查曲库文件与手机副本…')
        self.delete_worker = DeletePlanWorker(path, self.directory, resolve_path(self.player_bar.settings.get('work_dir','phone')), self)
        self.delete_worker.ready.connect(self.confirm_delete)
        self.delete_worker.failed.connect(lambda text: QMessageBox.warning(self, '无法删除', text) if not self.closing else None)
        self.delete_worker.finished.connect(self.delete_plan_finished)
        self.delete_worker.start()

    def delete_plan_finished(self):
        worker, self.delete_worker = self.delete_worker, None
        if worker: worker.deleteLater()
        if not self.closing: self.populate()

    def confirm_delete(self, plan):
        if self.closing: return
        box = QMessageBox(self)
        box.setWindowTitle('删除歌曲')
        box.setIcon(QMessageBox.Warning)
        copies = sum(item['kind'] == '手机副本' for item in plan)
        box.setText(f'将曲库歌曲和 {copies} 个内容一致的手机副本移到回收站？')
        box.setInformativeText(Path(plan[0]['path']).name + '\n可在 Windows 回收站恢复；同名但内容不同的文件不删除。')
        box.setDetailedText('\n'.join(f'{item["kind"]}：{item["path"]}' for item in plan))
        box.setStandardButtons(QMessageBox.Yes | QMessageBox.No)
        box.button(QMessageBox.Yes).setText('移到回收站')
        box.button(QMessageBox.No).setText('取消')
        box.setDefaultButton(QMessageBox.No)
        if box.exec_() == QMessageBox.Yes: self.execute_delete(plan)

    def execute_delete(self, plan):
        from file_actions import recycle_plan
        try:
            self.player_bar.forget_paths([item['path'] for item in plan])
            recycle_plan(plan, self.directory, resolve_path(self.player_bar.settings.get('work_dir','phone')), int(self.winId()))
        except (OSError, ValueError, RuntimeError) as error:
            QMessageBox.warning(self, '删除未完成', str(error))
        finally:
            self.tracks = [track for track in self.tracks if os.path.isfile(track['path'])]
            self.populate()
            self.refresh()
            self.files_removed.emit()

    def shutdown(self):
        self.closing = True
        if self.delete_worker: self.delete_worker.requestInterruption()
        self.startup_timer.stop()
        self.needs_refresh = False
        if self.worker:
            self.worker.requestInterruption()
        lyrics_stopped = self.lyrics.shutdown()
        return lyrics_stopped and (self.worker is None or not self.worker.isRunning()) and (self.delete_worker is None or not self.delete_worker.isRunning())
