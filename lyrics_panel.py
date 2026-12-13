"""One lightweight lyric list driven by existing playback signals, not a new timer."""
from PyQt5.QtCore import Qt, QThread, QTimer, pyqtSignal, QSize
from PyQt5.QtGui import QColor, QFont
from PyQt5.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
                             QListWidget, QListWidgetItem, QAbstractItemView, QMenu,
                             QFileDialog, QMessageBox, QDialog, QFormLayout, QLineEdit,
                             QDialogButtonBox)
from lyrics import LyricCache, LyricProviders, SearchCancelled, parse_lyrics, local_lyrics, read_lyric_file
from runtime_paths import resolve_path


class LyricSearchWorker(QThread):
    ready = pyqtSignal(int, dict)

    def __init__(self, generation, track, providers, parent):
        super().__init__(parent)
        self.generation, self.track, self.providers = generation, track, providers

    def run(self):
        try:
            result = self.providers.search(self.track, self.isInterruptionRequested)
            if not self.isInterruptionRequested(): self.ready.emit(self.generation, result)
        except SearchCancelled: pass
        except Exception: self.ready.emit(self.generation, {'error': '歌词获取失败，可重试或导入 LRC'})


class LyricsPanel(QWidget):
    preferences_changed = pyqtSignal()
    seek_requested = pyqtSignal(int)

    def __init__(self, settings, parent=None):
        super().__init__(parent)
        self.settings = settings
        self.track = None
        self.result = {}
        self.document = parse_lyrics('')
        self.active = -1
        self.position = 0
        self.offset = 0
        self.dark = False
        self.generation = 0
        self.worker = None
        self.pending = None
        self.closed = False
        self.cache = LyricCache(resolve_path('lyrics-cache'))
        self.providers = LyricProviders()
        self.debounce = QTimer(self)
        self.debounce.setSingleShot(True)
        self.debounce.setInterval(450)
        self.debounce.timeout.connect(self.start_pending)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        row = QHBoxLayout()
        title = QLabel('歌词')
        title.setObjectName('lyricsHeading')
        row.addWidget(title)
        row.addStretch()
        self.search_button = QPushButton('找词')
        self.search_button.setObjectName('quietButton')
        self.search_button.setToolTip('校正歌名、歌手后重新匹配；不修改歌曲标签')
        self.search_button.clicked.connect(self.search_dialog)
        row.addWidget(self.search_button)
        self.more_button = QPushButton('选项')
        self.more_button.setObjectName('quietButton')
        self.more_button.setToolTip('导入歌词、调整同步时间、联网开关')
        self.more_button.setFixedWidth(72)
        self.menu = QMenu(self)
        self.menu.addAction('导入 LRC / TXT…', self.import_file)
        self.menu.addSeparator()
        self.menu.addAction('歌词提前 0.5 秒', lambda: self.adjust_offset(500))
        self.menu.addAction('歌词延后 0.5 秒', lambda: self.adjust_offset(-500))
        self.menu.addAction('重置同步时间', lambda: self.adjust_offset(-self.offset))
        self.menu.addSeparator()
        self.online_action = self.menu.addAction('自动联网找词')
        self.online_action.setCheckable(True)
        self.online_action.setChecked(settings.get('lyrics_online', True))
        self.online_action.toggled.connect(self.set_online)
        self.more_button.setMenu(self.menu)
        row.addWidget(self.more_button)
        layout.addLayout(row)
        self.status = QLabel('播放歌曲后显示歌词')
        self.status.setObjectName('secondaryLabel')
        self.status.setWordWrap(True)
        self.status.setToolTip('优先读取同名 LRC / 内嵌歌词；联网仅发送歌名、歌手、时长，不上传音频。')
        layout.addWidget(self.status)
        self.list = QListWidget()
        self.list.setObjectName('lyricsList')
        self.list.setSelectionMode(QAbstractItemView.NoSelection)
        self.list.setWordWrap(True)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.list.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.list.itemDoubleClicked.connect(self.seek_line)
        self.list.setMinimumHeight(100)
        layout.addWidget(self.list, 1)
        self.search_button.setEnabled(False)
        self.more_button.setEnabled(False)

    def set_dark(self, dark):
        self.dark = dark
        for row in range(self.list.count()): self.style_line(row, row == self.active)

    def cancel(self):
        self.generation += 1
        self.debounce.stop()
        self.pending = None
        if self.worker: self.worker.requestInterruption()

    def clear_track(self):
        self.cancel()
        self.track, self.result = None, {}
        self.document = parse_lyrics('')
        self.active = -1
        self.list.clear()
        self.status.setText('播放歌曲后显示歌词')
        self.search_button.setEnabled(False)
        self.more_button.setEnabled(False)

    def load_track(self, track, allow_online=True):
        self.cancel()
        self.track = dict(track)
        self.closed = False
        self.position = 0
        self.result = {}
        self.offset = 0
        self.list.clear()
        self.document = parse_lyrics('')
        self.active = -1
        self.search_button.setEnabled(True)
        self.more_button.setEnabled(True)
        cached = self.cache.get(track)
        local = local_lyrics(track['path'])
        result = cached if cached.get('manual') and cached.get('text') else local or cached
        if result.get('text'):
            self.apply_result({**result, 'offset_ms': cached.get('offset_ms', 0)})
        elif not self.online_action.isChecked() or not allow_online:
            self.status.setText('播放时自动找词 · 也可导入 LRC' if not allow_online else '未找到本地歌词 · 可导入 LRC')
        elif cached.get('missing'):
            self.status.setText('暂未匹配到 · 点“找词”重试或导入 LRC')
        else:
            self.queue_search(track)

    def queue_search(self, query):
        self.cancel()
        self.pending = (self.generation, dict(query))
        self.status.setText('正在联网匹配歌词…')
        self.debounce.start()

    def start_pending(self):
        if self.closed or self.worker or not self.pending: return
        generation, track = self.pending
        self.pending = None
        self.worker = LyricSearchWorker(generation, track, self.providers, self)
        self.worker.ready.connect(self.accept_result)
        self.worker.finished.connect(self.worker_finished)
        self.worker.start()

    def worker_finished(self):
        worker = self.worker
        self.worker = None
        if worker: worker.deleteLater()
        if self.pending and not self.closed: self.debounce.start()

    def accept_result(self, generation, result):
        if generation != self.generation or self.closed: return
        if result.get('error'):
            self.status.setText(result['error'])
            return
        if result.get('missing'):
            self.status.setText('暂未匹配到 · 点“找词”校正或导入 LRC')
        else:
            self.apply_result(result)
        try: self.cache.save(self.track, result)
        except (OSError, ValueError): self.status.setText(self.status.text() + ' · 缓存未保存')

    def apply_result(self, result):
        self.result = dict(result)
        self.offset = int(result.get('offset_ms', 0))
        self.document = parse_lyrics(result.get('text', ''))
        self.active = -1
        self.list.clear()
        for index, line in enumerate(self.document.lines):
            item = QListWidgetItem(line)
            item.setTextAlignment(Qt.AlignCenter)
            item.setData(Qt.UserRole, index)
            self.list.addItem(item)
            self.style_line(index, False)
        self.update_status()
        self.size_lines()
        self.set_position(self.position)

    def update_status(self):
        kind = '同步歌词 · 双击跳转' if self.document.synced else '纯文本歌词 · 可手动滚动'
        adjustment = f' · {"提前" if self.offset > 0 else "延后"} {abs(self.offset)/1000:g}s' if self.offset else ''
        self.status.setText(self.result.get('source', '歌词') + ' · ' + kind + adjustment)

    def style_line(self, row, active):
        item = self.list.item(row)
        if not item: return
        item.setForeground(QColor(('#c4e2cd' if self.dark else '#406c56') if active else ('#a3b4a8' if self.dark else '#849087')))
        font = QFont(self.font())
        font.setPixelSize(15)
        font.setBold(active)
        item.setFont(font)

    def set_position(self, position):
        self.position = int(position)
        index = self.document.index_at(self.position, self.offset)
        if index == self.active: return
        self.style_line(self.active, False)
        self.active = index
        self.style_line(index, True)
        if index >= 0 and self.isVisible():
            self.list.scrollToItem(self.list.item(index), QAbstractItemView.PositionAtCenter)

    def seek_line(self, item):
        if self.document.synced:
            self.seek_requested.emit(max(0, self.document.times[item.data(Qt.UserRole)] - self.offset))

    def size_lines(self):
        width = max(100, self.list.viewport().width() - 18)
        for row in range(self.list.count()):
            item = self.list.item(row)
            from PyQt5.QtGui import QFontMetrics
            metrics = QFontMetrics(item.font())
            rect = metrics.boundingRect(0, 0, width, 10000, Qt.TextWordWrap | Qt.AlignCenter, item.text())
            item.setSizeHint(QSize(width, max(40, rect.height() + 24)))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.size_lines()

    def showEvent(self, event):
        super().showEvent(event)
        if self.active >= 0: self.list.scrollToItem(self.list.item(self.active), QAbstractItemView.PositionAtCenter)

    def adjust_offset(self, delta):
        if not self.result.get('text'): return
        self.offset = max(-60000, min(60000, self.offset + delta))
        self.result['offset_ms'] = self.offset
        try: self.cache.save(self.track, self.result)
        except OSError: pass
        self.update_status()
        self.set_position(self.position)

    def set_online(self, enabled):
        self.settings['lyrics_online'] = enabled
        self.preferences_changed.emit()
        if not enabled: self.cancel()
        if self.track and not self.result.get('text'): self.load_track(self.track)

    def search_dialog(self):
        if not self.track: return
        dialog = QDialog(self)
        dialog.setWindowTitle('匹配歌词')
        layout = QFormLayout(dialog)
        title = QLineEdit(self.track['title'])
        artist = QLineEdit(self.track.get('artist', ''))
        layout.addRow('歌名', title)
        layout.addRow('歌手', artist)
        note = QLabel('仅用于找词，不改标签、不上传音频。\n按当前时长匹配，不强行套用其他版本。')
        note.setObjectName('secondaryLabel')
        layout.addRow(note)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText('联网找词')
        buttons.button(QDialogButtonBox.Cancel).setText('取消')
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addRow(buttons)
        if dialog.exec_() == QDialog.Accepted and title.text().strip():
            self.result = {}
            self.document = parse_lyrics('')
            self.list.clear()
            self.active = -1
            self.queue_search({**self.track, 'title': title.text().strip(), 'artist': artist.text().strip()})

    def import_file(self):
        path, _ = QFileDialog.getOpenFileName(self, '选择歌词文件', '', '歌词文件 (*.lrc *.LRC *.txt);;所有文件 (*)')
        if not path: return
        try: self.import_path(path)
        except (OSError, ValueError) as error: QMessageBox.warning(self, '无法导入歌词', str(error))

    def import_path(self, path):
        text = read_lyric_file(path)
        if not parse_lyrics(text).lines: raise ValueError('文件中没有可显示的歌词')
        self.cancel()
        result = {'text': text, 'source': '手动导入', 'manual': True}
        self.apply_result(result)
        self.cache.save(self.track, result)

    def shutdown(self):
        self.closed = True
        self.cancel()
        return self.worker is None or not self.worker.isRunning()
