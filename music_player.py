"""Integrated local library and playback."""
import os
import random
from pathlib import Path

from PyQt5.QtCore import Qt, QThread, QUrl, pyqtSignal
from PyQt5.QtMultimedia import QMediaContent, QMediaPlayer
from PyQt5.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
                             QLineEdit, QSlider, QComboBox, QTableWidget, QTableWidgetItem,
                             QHeaderView, QAbstractItemView, QSizePolicy, QSplitter)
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
        if last and os.path.isfile(resolve_path(last)):
            self.resume_position = int(settings.get('last_position', 0))
            self.set_queue([resolve_path(last)], 0, autoplay=False)

    def set_queue(self, paths, index=0, autoplay=True):
        paths = [os.path.abspath(path) for path in paths if os.path.isfile(path)]
        if not paths: return
        self.queue = paths
        self.index = max(0, min(index, len(paths) - 1))
        path = self.queue[self.index]
        self.now_playing.setText(Path(path).stem)
        self.now_playing.setToolTip(path)
        self.player.setMedia(QMediaContent(QUrl.fromLocalFile(path)))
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
            self.settings['last_position'] = self.player.position()


class MusicLibraryPage(QWidget):
    def __init__(self, player, directory, parent=None):
        super().__init__(parent)
        self.player_bar = player
        self.directory = directory
        self.tracks = []
        self.worker = None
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
        layout.addWidget(self.table, 1)
        self.filter.textChanged.connect(self.populate)
        self.refresh_button.clicked.connect(self.refresh)
        player.track_changed.connect(self.show_track)
        player.player.stateChanged.connect(self.show_play_state)
        if player.queue:
            self.show_track(player.queue[player.index])

    def set_dark(self, dark):
        self.cover.dark = dark
        self.cover.update()
        self.lyrics.set_dark(dark)

    def save_splitter(self, *_):
        self.player_bar.settings['listening_width'] = self.splitter.sizes()[1]
        self.player_bar.preferences_changed.emit()

    def show_play_state(self, state):
        self.playback_label.setText({QMediaPlayer.PlayingState: '正在聆听', QMediaPlayer.PausedState: '已暂停'}.get(state, '待播放'))

    def show_track(self, path):
        track = self.cache.get(path, {}).get('track') or track_metadata(path)
        self.track_title.setText(track['title'])
        self.track_artist.setText(track['artist'] or '未知歌手')
        self.track_details.setText(f'{track["format"]} · {clock_text(track["duration"])}')
        self.cover.set_track(path, track['title'])
        self.track_title.setToolTip(path)
        self.show_play_state(self.player_bar.player.state())
        self.lyrics.load_track(track)

    def refresh(self):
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

    def shutdown(self):
        self.needs_refresh = False
        if self.worker:
            self.worker.requestInterruption()
        lyrics_stopped = self.lyrics.shutdown()
        return lyrics_stopped and (self.worker is None or not self.worker.isRunning())
