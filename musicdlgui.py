'''
Function:
    Implementation of MusicdlGUI
Author:
    Zhenchao Jin
WeChat Official Account (微信公众号):
    Charles的皮卡丘
'''
import os
import sys
import json
import uuid
import subprocess
from PyQt5 import QtCore
from PyQt5.QtGui import QIcon, QCursor, QKeySequence
from PyQt5.QtCore import Qt, QTimer
from PyQt5.QtWidgets import (QApplication, QWidget, QVBoxLayout, QHBoxLayout,
                             QGroupBox, QLabel, QLineEdit, QPushButton,
                             QCheckBox, QTableWidget, QTableWidgetItem, QProgressBar, QMenu,
                             QMessageBox, QHeaderView, QAbstractItemView,
                             QGridLayout, QDialog, QListWidget, QListWidgetItem, QShortcut, QSizePolicy, QComboBox, QTabWidget, QButtonGroup)
def touchdir(directory):
    os.makedirs(directory, exist_ok=True)

# Import custom modules
from workspace_styles import get_stylesheet
from components import SortableTableWidgetItem
from logger import (setup_logger, log_app_start, log_app_exit, log_search_start,
                   log_search_result, log_search_error, log_search_complete,
                   log_download_start, log_download_success, log_download_error,
                   log_settings_saved, log_theme_changed, log_info, log_error)
from local_library import LocalLibrary
from library_store import download_filename
from runtime_paths import resolve_path, portable_settings, default_settings, DEFAULT_LIBRARY_DIRS, APP_DIR
from ui_state import song_key, read_json, write_json, snapshot_results
from music_player import PlayerBar, MusicLibraryPage


class LocalMatchWorker(QtCore.QThread):
    ready = QtCore.pyqtSignal(str, list, str)

    def __init__(self, library, query, organized_directory):
        super().__init__()
        self.library, self.query = library, query
        self.organized_directory = organized_directory
        self.tracks = tuple(library.tracks)

    def run(self):
        try:
            groups = self.library.grouped_search(self.query, self.organized_directory, self.tracks)
            self.ready.emit(self.query, groups, '')
        except Exception as exc:
            self.ready.emit(self.query, [], str(exc))


class LocalIndexWorker(QtCore.QThread):
    ready = QtCore.pyqtSignal(list)

    def __init__(self, directories):
        super().__init__()
        self.directories = directories

    def run(self):
        library = LocalLibrary(self.directories, auto_refresh=False)
        library.refresh(self.isInterruptionRequested)
        if not self.isInterruptionRequested(): self.ready.emit(library.tracks)


class MusicdlGUI(QWidget):
    """
    Main GUI window for MusicdlGUI application
    """
    def __init__(self):
        super(MusicdlGUI, self).__init__()
        # Initialize logger
        setup_logger()
        log_app_start()
        
        # Load settings first
        self.load_settings()
        self.session_file = APP_DIR / 'ui-state.json'
        self.session = read_json(self.session_file)
        self.remembered_checks = set(self.session.get('checked', []))
        self.results_keyword = self.session.get('keyword', '')
        self.results_restored = False
        self.local_library = LocalLibrary(self.library_directories(), auto_refresh=False)
        self.index_worker = None
        self.local_match_worker = None
        self.local_pending_update = False
        
        # Apply modern style
        self.is_dark = self.settings.get('is_dark', False)
        self.setStyleSheet(get_stylesheet(self.is_dark))
        
        # Initialize
        self.setWindowTitle('音乐工作台 · 下载与听歌')
        icon_path = os.path.join(os.path.dirname(__file__), 'icon.ico')
        if os.path.exists(icon_path):
            self.setWindowIcon(QIcon(icon_path))
        
        self.setMinimumSize(980, 760)
        self.resize(1120, 860)
        self.initialize()
        
        # UI Elements
        self.init_ui()
        self.music_page.filter.setFocus()
    
    def init_ui(self):
        """Initialize user interface"""
        main_layout = QVBoxLayout()
        main_layout.setContentsMargins(18, 12, 18, 12)
        main_layout.setSpacing(8)
        
        # Header / Title and Settings
        self._init_header(main_layout)
        self.tabs = QTabWidget()
        download_page = QWidget()
        download_layout = QVBoxLayout(download_page)
        download_layout.setContentsMargins(0, 6, 0, 0)
        download_layout.setSpacing(6)
        
        # Search Engine Section
        self._init_search_engine_section(download_layout)
        
        # Search Status Checklist Section (New)
        self._init_status_section(download_layout)
        
        # Keyword Search Section
        self._init_keyword_section(download_layout)
        self._init_local_section(download_layout)
        
        # Table Section
        self._init_table_section(download_layout)
        
        # Progress and Status Section
        self._init_progress_section(download_layout)
        self.tabs.addTab(download_page, '搜索下载')
        self.player_bar = PlayerBar(self.settings, self)
        library_dir = resolve_path(self.settings.get('organized_dir') or self.library_directories()[0])
        self.music_page = MusicLibraryPage(self.player_bar, library_dir)
        self.music_page.files_removed.connect(self.refresh_library)
        self.tabs.insertTab(0, self.music_page, '我的音乐')
        self.tabs.setCurrentIndex(0)
        self.tabs.tabBar().hide()
        self.tabs.currentChanged.connect(self.sync_navigation)
        self.sync_navigation(0)
        self.music_page.set_dark(self.is_dark)
        main_layout.addWidget(self.tabs, 1)
        main_layout.addWidget(self.player_bar)
        
        self.setLayout(main_layout)
        
        # Context menu
        self.context_menu = QMenu(self)
        self.action_download = self.context_menu.addAction('下载这首歌')
        
        # Connect signals
        self.button_keyword.clicked.connect(lambda: self.search())
        self.button_online.clicked.connect(lambda: self.search(force_online=True))
        self.button_stop.clicked.connect(self.stop_search)
        self.button_settings.clicked.connect(self.open_settings)
        self.results_table.setContextMenuPolicy(QtCore.Qt.CustomContextMenu)
        self.results_table.customContextMenuRequested.connect(self.mouseclick)
        self.action_download.triggered.connect(self.download)
        self.lineedit_keyword.returnPressed.connect(self.search)
        self.local_timer = QTimer(self)
        self.local_timer.setSingleShot(True)
        self.local_timer.setInterval(180)
        self.local_timer.timeout.connect(self.update_local_results)
        self.lineedit_keyword.textChanged.connect(lambda: self.local_timer.start())
        self.results_table.itemChanged.connect(self.update_selection_count)
        self.results_table.itemChanged.connect(self.schedule_session_save)
        self.session_timer = QTimer(self)
        self.session_timer.setInterval(150)
        self.session_timer.setSingleShot(True)
        self.session_timer.timeout.connect(self.save_session)
        for checkbox in self.check_boxes:
            checkbox.toggled.connect(self.save_preferences)
        self.search_limit.currentIndexChanged.connect(self.save_preferences)
        self.player_bar.preferences_changed.connect(self.save_settings)
        self.search_shortcut = QShortcut(QKeySequence('Ctrl+L'), self)
        self.search_shortcut.activated.connect(self.focus_search)
        self.update_local_results()
        self.update_selection_count()
        self.restore_session()
        self.index_timer = QTimer(self)
        self.index_timer.setSingleShot(True)
        self.index_timer.timeout.connect(self.start_local_index)
        self.index_timer.start(600)

    def start_local_index(self):
        self.index_worker = LocalIndexWorker(self.library_directories())
        self.index_worker.ready.connect(self.accept_local_index)
        self.index_worker.finished.connect(self.finish_local_index)
        self.index_worker.start()

    def accept_local_index(self, tracks):
        if self.index_worker and not self.index_worker.isInterruptionRequested():
            self.local_library.tracks = tracks
            self.update_local_results()

    def finish_local_index(self):
        worker, self.index_worker = self.index_worker, None
        if worker: worker.deleteLater()

    def _init_header(self, main_layout):
        """Initialize header section with title and buttons"""
        header_layout = QHBoxLayout()
        header_layout.setSpacing(15)
        title_label = QLabel('MUSIC  /  音乐工作台')
        title_label.setObjectName('brandLabel')
        header_layout.addWidget(title_label)
        header_layout.addSpacing(32)
        self.navigation = QButtonGroup(self)
        for index, text in enumerate(('我的音乐', '搜索下载')):
            button = QPushButton(text)
            button.setObjectName('navButton')
            button.setCheckable(True)
            button.setCursor(Qt.PointingHandCursor)
            button.clicked.connect(lambda checked, page=index: self.tabs.setCurrentIndex(page))
            self.navigation.addButton(button, index)
            header_layout.addWidget(button)
        
        self.button_theme = QPushButton('切换明暗')
        self.button_theme.setCursor(Qt.PointingHandCursor)
        self.button_theme.setObjectName('quietButton')
        self.button_theme.clicked.connect(self.toggle_theme)
        
        self.button_settings = QPushButton('设置')
        self.button_settings.setCursor(Qt.PointingHandCursor)
        self.button_settings.setObjectName('quietButton')
        
        header_layout.addStretch()
        header_layout.addWidget(self.button_theme)
        header_layout.addWidget(self.button_settings)
        main_layout.addLayout(header_layout)

    def sync_navigation(self, index):
        self.navigation.button(index).setChecked(True)
        self.focus_search()

    def _init_search_engine_section(self, main_layout):
        """Initialize search engine selection section"""
        engine_group = QGroupBox('在线来源 · 建议选择 2–3 个')
        engine_group.setMaximumHeight(65)
        engine_layout = QHBoxLayout()
        engine_layout.setContentsMargins(10, 10, 10, 6)
        
        self.src_names = ['QQMusicClient', 'KuwoMusicClient', 'MiguMusicClient', 
                         'QianqianMusicClient', 'KugouMusicClient', 'NeteaseMusicClient']
        fast_search_sources = {'KuwoMusicClient', 'MiguMusicClient'}
        self.check_boxes = []
        for src in self.src_names:
            display_name = self.source_name(src)
            cb = QCheckBox(display_name)
            cb.setProperty('client_name', src)  # Store the real client name
            cb.setCursor(Qt.PointingHandCursor)
            if src in self.settings.get('selected_sources', fast_search_sources):
                cb.setCheckState(QtCore.Qt.Checked)
            else:
                cb.setCheckState(QtCore.Qt.Unchecked)
            self.check_boxes.append(cb)
            engine_layout.addWidget(cb)
        engine_group.setLayout(engine_layout)
        main_layout.addWidget(engine_group)

    def _init_status_section(self, main_layout):
        """Initialize search status section"""
        self.status_group = QGroupBox('在线搜索进度')
        self.status_group.setMaximumHeight(65)
        self.status_group.setVisible(False)  # Hidden by default
        self.status_grid = QGridLayout()
        self.status_grid.setContentsMargins(10, 6, 10, 4)
        self.status_group.setLayout(self.status_grid)
        self.source_status_labels = {}
        main_layout.addWidget(self.status_group)

    def _init_keyword_section(self, main_layout):
        """Initialize keyword search section"""
        search_layout = QHBoxLayout()
        search_layout.setSpacing(15)
        self.lineedit_keyword = QLineEdit()
        self.lineedit_keyword.setClearButtonEnabled(True)
        self.lineedit_keyword.setPlaceholderText('输入歌名或歌手，按 Enter 先查本地；Ctrl+L 快速输入')
        self.lineedit_keyword.setFixedHeight(38)
        self.button_keyword = QPushButton('查找音乐')
        self.button_keyword.setObjectName('button_keyword')
        self.button_keyword.setCursor(Qt.PointingHandCursor)
        self.button_keyword.setMinimumWidth(110)
        self.button_keyword.setFixedHeight(38)
        self.button_online = QPushButton('直接搜在线')
        self.button_online.setFixedHeight(38)
        self.search_limit = QComboBox()
        for seconds in (12, 30, 60):
            self.search_limit.addItem(f'限时 {seconds} 秒', seconds)
        index = self.search_limit.findData(self.settings.get('search_timeout', 12))
        self.search_limit.setCurrentIndex(max(index, 0))
        self.search_limit.setToolTip('每个来源的等待上限；网络较慢时可延长，以免遗漏结果')
        self.button_stop = QPushButton('停止等待')
        self.button_stop.setEnabled(False)
        search_layout.addWidget(self.lineedit_keyword)
        search_layout.addWidget(self.button_keyword)
        search_layout.addWidget(self.button_online)
        search_layout.addWidget(self.search_limit)
        search_layout.addWidget(self.button_stop)
        main_layout.addLayout(search_layout)

    @staticmethod
    def source_name(source):
        return {'QQMusicClient': 'QQ 音乐', 'KuwoMusicClient': '酷我',
                'MiguMusicClient': '咪咕', 'QianqianMusicClient': '千千',
                'KugouMusicClient': '酷狗', 'NeteaseMusicClient': '网易云'}.get(source, source)

    def library_directories(self):
        roots = [resolve_path(path) for path in (self.settings.get('library_dirs') or DEFAULT_LIBRARY_DIRS)]
        roots.append(resolve_path(self.settings.get('organized_dir') or roots[0]))
        roots.append(resolve_path(self.settings.get('work_dir', 'phone')))
        return list(dict.fromkeys(roots))

    def _init_local_section(self, layout):
        group = QGroupBox('本地匹配')
        group.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Maximum)
        box = QVBoxLayout(group)
        row = QHBoxLayout()
        self.local_summary = QLabel()
        self.local_summary.setWordWrap(True)
        row.addWidget(self.local_summary, 1)
        self.local_toggle = QPushButton('展开详情')
        self.local_toggle.setCheckable(True)
        self.local_toggle.setEnabled(False)
        self.local_toggle.toggled.connect(self.toggle_local_details)
        row.addWidget(self.local_toggle)
        refresh = QPushButton('刷新曲库')
        refresh.clicked.connect(self.refresh_library)
        row.addWidget(refresh)
        box.addLayout(row)
        self.local_details = QWidget()
        details_layout = QVBoxLayout(self.local_details)
        details_layout.setContentsMargins(0, 0, 0, 0)
        details_layout.setSpacing(4)
        self.local_results = QListWidget()
        self.local_results.setFixedHeight(66)
        self.local_results.itemDoubleClicked.connect(lambda _: self.reveal_local())
        self.local_results.currentItemChanged.connect(self.update_local_locations)
        details_layout.addWidget(self.local_results)
        self.local_locations = QComboBox()
        self.local_locations.setToolTip('同一文件的所有存放位置；选择后点击定位')
        details_layout.addWidget(self.local_locations)
        buttons = QHBoxLayout()
        local_play = QPushButton('播放这首')
        local_play.clicked.connect(self.play_local_match)
        buttons.addWidget(local_play)
        buttons.addStretch()
        self.reveal_button = QPushButton('定位选中文件')
        self.reveal_button.clicked.connect(self.reveal_local)
        buttons.addWidget(self.reveal_button)
        details_layout.addLayout(buttons)
        box.addWidget(self.local_details)
        self.local_details.hide()
        layout.addWidget(group)

    def toggle_local_details(self, expanded):
        self.local_details.setVisible(expanded)
        self.local_toggle.setText('收起详情' if expanded else f'展开 {self.local_results.count()} 条')

    def play_local_match(self):
        path = self.local_locations.currentData()
        if path:
            self.player_bar.set_queue([path])

    def refresh_library(self):
        self.index_timer.stop()
        if self.index_worker: self.index_worker.requestInterruption()
        self.local_library.directories = tuple(self.library_directories())
        self.local_library.refresh()
        self.update_local_results()

    def update_local_results(self):
        query = self.lineedit_keyword.text().strip()
        self.local_results.clear()
        self.local_results.hide()
        self.local_locations.hide()
        self.reveal_button.hide()
        self.local_details.hide()
        self.local_toggle.setEnabled(False)
        if not query:
            self.local_summary.setText(f'已索引 {len(self.local_library.tracks)} 个文件（含保留副本）· 输入即可区分已整理与待整理')
            return
        self.local_summary.setText('正在比对本地文件内容…')
        if self.local_match_worker is not None:
            self.local_pending_update = True
            return
        self.local_pending_update = False
        organized = resolve_path(self.settings.get('organized_dir') or self.library_directories()[0])
        self.local_match_worker = LocalMatchWorker(self.local_library, query, organized)
        self.local_match_worker.ready.connect(self.display_local_groups)
        self.local_match_worker.finished.connect(self.finish_local_lookup)
        self.local_match_worker.start()

    def finish_local_lookup(self):
        self.local_match_worker = None
        if self.local_pending_update:
            self.local_pending_update = False
            self.update_local_results()

    def display_local_groups(self, query, groups, error):
        if query != self.lineedit_keyword.text().strip() or self.local_pending_update:
            return
        if error:
            self.local_summary.setText(f'本地文件比对未完成，请刷新曲库：{error}')
            return
        self.local_results.clear()
        for group in groups:
            status = ('同名文件内容不同，待核对' if group['needs_review'] else
                      '已入曲库，包含不同文件版本' if group.get('different_contents') else
                      '已整理，保留下载副本' if group['retained'] else
                      '已入曲库' if group['organized'] else '待整理，仅在下载目录')
            item = QListWidgetItem(f'【{status}】{group["name"]} · {len(group["paths"])} 个位置')
            item.setData(Qt.UserRole, group)
            item.setToolTip('\n'.join(group['paths']))
            self.local_results.addItem(item)
        if groups:
            self.local_results.setCurrentRow(0)
            organized_count = sum(group['organized'] and not group['needs_review'] for group in groups)
            review_count = sum(group['needs_review'] for group in groups)
            self.local_summary.setText(f'找到 {len(groups)} 个曲目/版本：已入曲库 {organized_count}，仅下载目录 {len(groups) - organized_count - review_count}，同名待核对 {review_count}')
        else:
            self.local_summary.setText('本地没有匹配文件 · 按 Enter 搜索在线来源')
        self.local_results.setVisible(bool(groups))
        self.local_locations.setVisible(bool(groups))
        self.reveal_button.setVisible(bool(groups))
        self.local_toggle.setEnabled(bool(groups))
        self.local_toggle.setText('收起详情' if self.local_toggle.isChecked() else f'展开 {len(groups)} 条')
        self.local_details.setVisible(bool(groups) and self.local_toggle.isChecked())

    def update_local_locations(self, current, previous=None):
        self.local_locations.clear()
        if current is None:
            return
        group = current.data(Qt.UserRole)
        organized = resolve_path(self.settings.get('organized_dir') or self.library_directories()[0])
        for path in group['paths']:
            label = '曲库' if self.local_library.is_inside(path, organized) else ('下载文件（需核对）' if group['needs_review'] else '保留的下载副本' if group['organized'] else '待整理的下载文件')
            size = os.path.getsize(path) / 1024 / 1024 if os.path.isfile(path) else 0
            self.local_locations.addItem(f'{label} · {size:.2f} MB · {path}', path)

    def reveal_local(self):
        path = self.local_locations.currentData()
        if path:
            if os.path.isfile(path):
                subprocess.Popen(['explorer.exe', '/select,', os.path.normpath(path)])
            else:
                self.refresh_library()
                self.label_task_info.setText('文件已移动或删除，曲库已刷新')

    def focus_search(self):
        field = self.music_page.filter if self.tabs.currentIndex() == 0 else self.lineedit_keyword
        field.setFocus()
        field.selectAll()

    def update_selection_count(self, *_):
        count = sum(self.results_table.item(row, 0) is not None and
                    self.results_table.item(row, 0).checkState() == Qt.Checked
                    for row in range(self.results_table.rowCount()))
        self.btn_download_selected.setText(f'下载选中（{count}）')
        if self.results_restored:
            self.btn_download_selected.setText(f'更新链接并下载（{count}）')
        self.btn_download_selected.setEnabled(count > 0 and not self.download_active)
        self.btn_download_selected.setToolTip('搜索中点击下载，会先停止其他来源的搜索，再下载已选歌曲')

    def set_busy(self):
        busy = self.search_active or self.download_active
        self.button_keyword.setEnabled(not busy)
        self.button_online.setEnabled(not busy)
        self.button_settings.setEnabled(not busy)
        self.button_stop.setEnabled(self.search_active)
        self.search_limit.setEnabled(not busy)
        self.action_download.setEnabled(not busy)
        self.update_selection_count()

    def open_download_directory(self):
        directory = resolve_path(self.settings.get('work_dir', 'phone'))
        os.makedirs(directory, exist_ok=True)
        os.startfile(directory)

    def open_library_directory(self):
        directory = resolve_path(self.settings.get('organized_dir') or self.library_directories()[0])
        os.makedirs(directory, exist_ok=True)
        os.startfile(directory)

    def storage_description(self):
        library = self.settings.get('organized_dir') or self.library_directories()[0]
        return f'手机副本：{self.settings.get("work_dir", "phone")}\n自动入库：{library} · 命名：歌手-歌名'

    def _init_table_section(self, main_layout):
        """Initialize results table section"""
        # Table action buttons
        table_action_layout = QHBoxLayout()
        table_action_layout.setSpacing(10)
        
        self.btn_select_all = QPushButton('全选')
        self.btn_select_all.clicked.connect(self.select_all_rows)

        self.btn_deselect_all = QPushButton('取消全选')
        self.btn_deselect_all.clicked.connect(self.deselect_all_rows)

        self.btn_download_selected = QPushButton('下载选中')
        self.btn_download_selected.setObjectName('primaryButton')
        self.btn_download_selected.clicked.connect(self.download_selected)
        
        table_action_layout.addWidget(self.btn_select_all)
        table_action_layout.addWidget(self.btn_deselect_all)
        table_action_layout.addWidget(self.btn_download_selected)
        table_action_layout.addStretch()
        folder_button = QPushButton('打开手机副本')
        folder_button.clicked.connect(self.open_download_directory)
        table_action_layout.addWidget(folder_button)
        library_button = QPushButton('打开曲库')
        library_button.clicked.connect(self.open_library_directory)
        table_action_layout.addWidget(library_button)
        main_layout.addLayout(table_action_layout)
        
        # Results table
        self.results_table = QTableWidget()
        self.results_table.setMinimumHeight(150)
        self.results_table.setColumnCount(7)
        self.results_table.setHorizontalHeaderLabels(['选择', '歌手', '歌名', '大小', '时长', '专辑', '来源'])
        self.results_table.verticalHeader().setDefaultSectionSize(42)
        
        header = self.results_table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.Stretch)
        header.setSectionResizeMode(0, QHeaderView.ResizeToContents)  # Checkbox column
        header.setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        header.setSortIndicatorShown(True)
        header.setSectionsClickable(True)
        header.setStyleSheet("QHeaderView::section { padding-right: 30px; }")
        
        self.results_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.results_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.results_table.setAlternatingRowColors(True)
        self.results_table.verticalHeader().setVisible(False)
        self.results_table.setShowGrid(False)
        self.results_table.setSortingEnabled(True)
        main_layout.addWidget(self.results_table, 1)

    def _init_progress_section(self, main_layout):
        """Initialize progress and status section"""
        bottom_layout = QVBoxLayout()
        bottom_layout.setSpacing(4)
        
        # Detailed task info
        self.label_task_info = QLabel('输入歌名开始 · 本地查找与在线下载都在这里')
        self.label_task_info.setWordWrap(True)
        self.label_task_info.setStyleSheet("color: #709782; font-weight: bold;")
        bottom_layout.addWidget(self.label_task_info)
        
        progress_layout = QHBoxLayout()
        progress_layout.setSpacing(15)
        self.label_download = QLabel('下载进度')
        self.bar_download = QProgressBar()
        self.bar_download.setValue(0)
        self.label_progress_detail = QLabel('0.0MB / 0.0MB')
        self.label_progress_detail.setMinimumWidth(120)
        self.label_progress_detail.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        
        progress_layout.addWidget(self.label_download)
        progress_layout.addWidget(self.bar_download)
        progress_layout.addWidget(self.label_progress_detail)
        bottom_layout.addLayout(progress_layout)
        
        dir_structure_text = {
            'flat': 'Flat/扁平',
            'source': 'By Source/按源',
            'date': 'By Date/按日期'
        }.get(self.settings.get('dir_structure', 'flat'), 'Flat/扁平')
        self.status_label = QLabel(self.storage_description())
        self.status_label.setWordWrap(True)
        self.status_label.setStyleSheet("color: #888888; font-size: 11px;")
        bottom_layout.addWidget(self.status_label)
        
        main_layout.addLayout(bottom_layout)

    def toggle_theme(self):
        """Toggle between light and dark theme"""
        self.is_dark = not self.is_dark
        self.settings['is_dark'] = self.is_dark
        self.save_settings()
        self.setStyleSheet(get_stylesheet(self.is_dark))
        self.music_page.set_dark(self.is_dark)
        log_theme_changed(self.is_dark)
    
    def load_settings(self):
        """Load settings from JSON file"""
        self.settings_file = str(APP_DIR / 'settings.json')
        try:
            if os.path.exists(self.settings_file):
                with open(self.settings_file, 'r', encoding='utf-8') as f:
                    self.settings = json.load(f)
            else:
                self.settings = default_settings()
        except:
            self.settings = default_settings()
        if 'organized_dir' not in self.settings and self.settings.get('library_dirs'):
            self.settings['organized_dir'] = self.settings['library_dirs'][0]
        if self.settings.get('ui_style') != 'zen':
            self.settings.update(ui_style='zen', is_dark=False)
        self.settings = portable_settings({**default_settings(), **self.settings})
    
    def save_settings(self):
        """Save settings to JSON file"""
        try:
            self.settings.update(portable_settings(self.settings))
            write_json(self.settings_file, self.settings)
            log_settings_saved()
        except Exception as e:
            log_error(f'保存设置失败: {str(e)}')
            QMessageBox.warning(self, 'Warning - 警告', f'Failed to save settings: {str(e)}')
    
    def open_settings(self):
        """Open settings dialog"""
        from dialogs import SettingsDialog
        dialog = SettingsDialog(self, self.settings)
        if dialog.exec_() == QDialog.Accepted:
            new_settings = dialog.get_settings()
            if new_settings:
                self.settings.update(new_settings)
                self.player_bar.settings = self.settings
                self.music_page.directory = resolve_path(self.settings.get('organized_dir') or self.library_directories()[0])
                self.music_page.refresh()
                self.refresh_library()
                self.save_settings()
                # Update theme if changed
                self.is_dark = self.settings.get('is_dark', False)
                self.setStyleSheet(get_stylesheet(self.is_dark))
                self.music_page.set_dark(self.is_dark)
                # Update status label with directory structure info
                dir_structure_text = {
                    'flat': 'Flat/扁平',
                    'source': 'By Source/按源',
                    'date': 'By Date/按日期'
                }.get(self.settings.get('dir_structure', 'flat'), 'Flat/扁平')
                self.status_label.setText(self.storage_description())
                self.status_label.setStyleSheet("color: #888888; font-size: 11px;")
                QMessageBox.information(self, 'Success - 成功', 'Settings saved successfully! - 设置保存成功！\n\n请重新搜索以应用新的Cookie设置。')
    
    def initialize(self):
        """Initialize application state"""
        self.search_results = {}
        self.music_records = {}
        self.music_client = None
        self.download_queue = []
        self.batch_download_total = 0
        self.batch_download_completed = 0
        self.batch_download_success = 0
        self.download_active = False
        self.search_active = False
        self.batch_failures = []

    def save_preferences(self, *_):
        self.settings['selected_sources'] = [cb.property('client_name') for cb in self.check_boxes if cb.isChecked()]
        self.settings['search_timeout'] = self.search_limit.currentData()
        self.save_settings()

    def checked_keys(self):
        return {self.results_table.item(row, 0).data(Qt.UserRole + 1)
                for row in range(self.results_table.rowCount())
                if self.results_table.item(row, 0) and self.results_table.item(row, 0).checkState() == Qt.Checked}

    def schedule_session_save(self, *_):
        present = {self.results_table.item(row, 0).data(Qt.UserRole + 1)
                   for row in range(self.results_table.rowCount()) if self.results_table.item(row, 0)}
        self.remembered_checks.difference_update(present)
        self.remembered_checks.update(self.checked_keys())
        self.session_timer.start()

    def save_session(self):
        try:
            write_json(self.session_file, {'keyword': self.results_keyword,
                'results': snapshot_results(self.search_results), 'checked': sorted(self.remembered_checks)})
        except OSError as error:
            log_error(f'未能保存勾选：{error}')

    def restore_session(self):
        cached = self.session.get('results')
        if isinstance(cached, dict) and cached:
            self.results_restored = True
            self.lineedit_keyword.setText(self.results_keyword)
            self.all_aggregated_results = cached
            self.display_search_results(cached)
            self.label_task_info.setText('已恢复上次结果与勾选 · 点击下载时会先更新过期链接')
    
    def mouseclick(self, pos):
        """Show context menu on right click"""
        item = self.results_table.itemAt(pos)
        if item is None:
            return
        self.results_table.selectRow(item.row())
        self.context_menu.move(QCursor().pos())
        self.context_menu.show()
    
    def download(self):
        """Handle download action (right-click single download)"""
        if self.download_active or self.search_active:
            QMessageBox.warning(self, 'Warning - 警告', 'A download is already in progress!\n正在下载中，请稍候！')
            return

        selected_items = self.results_table.selectedItems()
        if not selected_items:
            QMessageBox.warning(self, 'Warning - 警告', 'Please select a song to download!\n请先选择要下载的歌曲！')
            return
        
        # Get record_id from first column of selected row
        selected_row = selected_items[0].row()
        checkbox_item = self.results_table.item(selected_row, 0)
        if not checkbox_item:
            return
        record_id = checkbox_item.data(Qt.UserRole)
        song_info = self.music_records.get(record_id)
        if self.results_restored and song_info:
            checkbox_item.setCheckState(Qt.Checked)
            self.download_selected()
            return
        
        if not song_info:
            QMessageBox.warning(self, 'Warning - 警告', 'Song info not found!\n歌曲信息未找到！')
            return
        
        self.local_library.refresh()
        local_path = self.local_library.find(song_info.get('song_name'), song_info.get('singers'))
        if local_path:
            answer = QMessageBox.question(self, '发现相似本地文件',
                f'本地可能已有这首歌：\n\n{local_path}\n\n仍要下载当前版本吗？',
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
            if answer != QMessageBox.Yes:
                return
        self.batch_download_total = 1
        self.batch_download_completed = 0
        self.batch_download_success = 0
        self.batch_failures = []
        self._start_single_download(song_info)
    
    def _start_single_download(self, song_info):
        """Start downloading a single song"""
        self.download_active = True
        self.set_busy()
        download_dir = resolve_path(self.settings.get('work_dir', 'phone'))
        library_dir = resolve_path(self.settings.get('organized_dir') or self.library_directories()[0])
        
        try:
            touchdir(download_dir)
        except OSError as exc:
            message = f'无法写入下载目录：{exc}'
            QTimer.singleShot(0, lambda: self.download_finished(False, message, ''))
            return
        
        filename = download_filename(song_info)
        
        # UI updates
        self.label_task_info.setText(f'正在下载 {self.batch_download_completed + 1}/{self.batch_download_total}：{song_info["song_name"]} · {song_info["singers"]}')
        self.button_keyword.setEnabled(False)
        self.bar_download.setValue(0)
        self.label_progress_detail.setText('正在连接…')

        # Log download start
        log_download_start(song_info['song_name'], song_info['singers'], song_info['source'])
        
        # Start background download
        from workers import DownloadWorker
        self.download_worker = DownloadWorker(song_info, download_dir, filename, self.music_client, library_dir)
        self.download_worker.progress_sig.connect(self.update_download_progress)
        self.download_worker.finished_sig.connect(self.remember_download_result)
        self.download_worker.finished.connect(self.process_download_result)
        self.download_worker.start()

    def remember_download_result(self, success, msg, path):
        self.pending_download_result = (success, msg, path)

    def process_download_result(self):
        result = getattr(self, 'pending_download_result', (False, '下载未正常完成', ''))
        self.pending_download_result = (False, '下载未正常完成', '')
        self.download_finished(*result)

    def update_download_progress(self, percent, detail):
        """Update download progress bar"""
        self.bar_download.setValue(percent)
        self.label_progress_detail.setText(detail)

    def download_finished(self, success, msg, file_path):
        """Handle download completion"""
        if success:
            log_download_success(os.path.basename(file_path), file_path)
            self.last_download_path = file_path
        else:
            log_download_error('未知歌曲', msg)
            self.batch_failures.append(msg)
        self.batch_download_completed += 1
        self.batch_download_success += int(success)
        if self.download_queue:
            self._start_single_download(self.download_queue.pop(0))
        else:
            self.download_active = False
            self.set_busy()
            self.bar_download.setValue(100 if not self.batch_failures else 0)
            summary = f'下载并自动归档：成功 {self.batch_download_success}/{self.batch_download_total} 首'
            self.label_task_info.setText(summary + (' · 部分任务未完成，请查看详情' if self.batch_failures else ' · 手机副本和曲库都已保存，无需再整理'))
            self.label_progress_detail.setText('已完成' if not self.batch_failures else '部分或全部失败')
            self.refresh_library()
            self.music_page.refresh()
            if self.batch_failures:
                dialog = QMessageBox(QMessageBox.Warning, '有下载或曲库归档未完成',
                    summary + '\n请展开详情查看原因；已下载的原文件会保留，不会因归档失败而删除。', parent=self)
                dialog.setDetailedText('\n\n'.join(self.batch_failures))
                dialog.exec_()
    
    def select_all_rows(self):
        """Select all checkboxes in the table"""
        for row in range(self.results_table.rowCount()):
            item = self.results_table.item(row, 0)
            if item:
                item.setCheckState(Qt.Checked)
    
    def deselect_all_rows(self):
        """Deselect all checkboxes in the table"""
        for row in range(self.results_table.rowCount()):
            item = self.results_table.item(row, 0)
            if item:
                item.setCheckState(Qt.Unchecked)
    
    def download_selected(self):
        """Download all checked songs"""
        if self.search_active:
            self.pending_batch_download = True
            self.stop_search()
            return
        if self.download_active:
            QMessageBox.warning(self, 'Warning - 警告', 'A download is already in progress!\n正在下载中，请稍候！')
            return

        if self.results_restored:
            keys = self.checked_keys()
            if not keys: return
            sources = list(dict.fromkeys(song['source'] for song in self.music_records.values() if song_key(song) in keys))
            self.pending_batch_download = True
            self.lineedit_keyword.setText(self.results_keyword)
            self.search(force_online=True, wanted_keys=keys, forced_sources=sources)
            return
        
        # Collect all checked songs
        songs_to_download = []
        for row in range(self.results_table.rowCount()):
            item = self.results_table.item(row, 0)
            if item and item.checkState() == Qt.Checked:
                record_id = item.data(Qt.UserRole)
                song_info = self.music_records.get(record_id)
                if song_info:
                    songs_to_download.append(song_info)
        
        if not songs_to_download:
            QMessageBox.warning(self, 'Warning - 警告', 'Please check at least one song to download!\n请至少勾选一首歌曲！')
            return
        
        # Initialize batch download
        self.download_queue = songs_to_download[1:]  # All except first
        self.batch_download_total = len(songs_to_download)
        self.batch_download_completed = 0
        self.batch_download_success = 0
        self.batch_failures = []
        
        # Start first download
        first_song = songs_to_download[0]
        self._start_single_download(first_song)
    
    def search(self, force_online=False, wanted_keys=None, forced_sources=None):
        """Handle search action"""
        if self.search_active or self.download_active:
            return

        # Selected music sources
        music_sources = []
        for cb in self.check_boxes:
            if cb.isChecked():
                music_sources.append(cb.property('client_name'))
        if forced_sources:
            music_sources = forced_sources
        
        # Keyword
        keyword = self.lineedit_keyword.text().strip()
        if not keyword:
            QMessageBox.warning(self, 'Warning - 警告', 'Please enter a keyword!\n请输入关键词！')
            return

        # Check the local library in the same window before doing the online search.
        self.refresh_library()
        local_matches = self.local_library.search_keyword(keyword)
        if local_matches and not force_online:
            self.results_table.setRowCount(0)
            self.music_records = {}
            self.update_selection_count()
            self.label_task_info.setText('本地有匹配：上方将显示整理状态和所有存放位置 · 仍可直接搜在线')
            return
        if not music_sources:
            self.label_task_info.setText('请先勾选至少一个在线来源，再搜索')
            return
        if wanted_keys is not None:
            self.remembered_checks = set(wanted_keys)
        elif keyword != self.results_keyword:
            self.remembered_checks.clear()
        self.results_keyword = keyword
        self.results_restored = False
        self.settings['selected_sources'] = [cb.property('client_name') for cb in self.check_boxes if cb.isChecked()]
        self.settings['search_timeout'] = self.search_limit.currentData()
        self.save_settings()
        self.search_active = True
        self.set_busy()
        
        # UI Setup for Checklist
        self.label_task_info.setText(f'正在搜索“{keyword}”… 可在下方查看各来源进度')
        self.button_keyword.setEnabled(False)
        self.results_table.setRowCount(0)
        self.music_records = {}
        self.all_aggregated_results = {}
        self.completed_sources_count = 0
        self.total_sources_to_search = len(music_sources)
        
        # Reset and show status checklist
        # Clear old status widgets
        while self.status_grid.count():
            child = self.status_grid.takeAt(0)
            if child.widget():
                child.widget().deleteLater()
        
        self.source_status_labels = {}
        row, col = 0, 0
        for source in music_sources:
            display_name = self.source_name(source)
            label = QLabel(f"{display_name} · 搜索中")
            label.setStyleSheet("color: #709782;")
            self.source_status_labels[source] = label
            self.status_grid.addWidget(label, row, col)
            col += 1
            if col > 2:  # 3 columns
                col = 0
                row += 1
        
        self.status_group.setVisible(True)
        
        # Log search start
        log_search_start(keyword, music_sources)
        
        # Start search worker
        from workers import SearchWorker
        self.search_worker = SearchWorker(music_sources, keyword, self.settings)
        self.search_worker.finished_sig.connect(self.handle_source_success)
        self.search_worker.error_sig.connect(self.handle_source_error)
        self.search_worker.client_ready_sig.connect(self.handle_client_ready)
        self.search_worker.finished.connect(self.handle_all_finished)
        self.search_worker.start()

    def stop_search(self):
        if self.search_active:
            self.search_worker.requestInterruption()
            self.button_stop.setEnabled(False)
            self.label_task_info.setText('正在停止等待 · 已返回的结果会保留')

    def handle_client_ready(self, client):
        """Handle music client ready signal"""
        self.music_client = client

    def handle_source_success(self, source_name, results):
        """Handle successful search from a source"""
        self.all_aggregated_results[source_name] = results
        display_name = self.source_name(source_name)
        count = len(results)
        label = self.source_status_labels.get(source_name)
        if label:
            label.setText(f"{display_name} · {count} 个结果")
            label.setStyleSheet("color: #28a745; font-weight: bold;")
        self.completed_sources_count += 1
        log_search_result(source_name, count)
        self.display_search_results(self.all_aggregated_results)
        self.label_task_info.setText(f'已返回 {self.completed_sources_count}/{self.total_sources_to_search} 个来源 · 可勾选下载，无需等其他来源')

    def handle_source_error(self, source_name, error_msg):
        """Handle search error from a source"""
        display_name = self.source_name(source_name)
        label = self.source_status_labels.get(source_name)
        if label:
            label.setText(f"{display_name} · 未完成")
            label.setToolTip(error_msg)
            label.setStyleSheet("color: #dc3545;")
        self.completed_sources_count += 1
        log_search_error(source_name, error_msg)

    def handle_all_finished(self):
        """Handle completion of all searches"""
        self.search_active = False
        self.set_busy()
        
        # Log search complete
        total_results = sum(len(results) for results in self.all_aggregated_results.values())
        self.label_task_info.setText(f'找到 {total_results} 个在线结果 · 勾选后点击“下载选中”' if total_results else
            '没有找到在线结果 · 尝试更短的歌名、加上歌手，或换一个来源')
        log_search_complete(total_results)
        
        self.update_selection_count()
        if getattr(self, 'pending_batch_download', False):
            self.pending_batch_download = False
            QTimer.singleShot(0, self.download_selected)

    def display_search_results(self, search_results):
        """Display search results in table"""
        checked = self.remembered_checks | {self.results_table.item(row, 0).data(Qt.UserRole + 1)
                   for row in range(self.results_table.rowCount())
                   if self.results_table.item(row, 0) and self.results_table.item(row, 0).checkState() == Qt.Checked}
        self.search_results = search_results
        
        # Update status after search
        total_results = sum(len(results) for results in self.search_results.values())
        dir_structure_text = {
            'flat': 'Flat/扁平',
            'source': 'By Source/按源',
            'date': 'By Date/按日期'
        }.get(self.settings.get('dir_structure', 'flat'), 'Flat/扁平')
        self.status_label.setText(self.storage_description() + f' · 在线结果 {total_results} 个')
        self.status_label.setStyleSheet("color: #28a745; font-size: 11px;")
        
        # Showing
        self.results_table.setSortingEnabled(False)
        self.results_table.blockSignals(True)
        self.results_table.horizontalHeader().setSortIndicatorShown(False)
        count, row = 0, 0
        for per_source_search_results in self.search_results.values():
            count += len(per_source_search_results)
        self.results_table.setRowCount(count)
        
        self.music_records = {}  # Clear old records
        for source, per_source_search_results in self.search_results.items():
            for source_row, per_source_search_result in enumerate(per_source_search_results):
                # Generate unique ID for this record
                record_id = str(uuid.uuid4())
                
                # Prepare data for sorting
                fs_str = per_source_search_result['file_size']
                fs_val = 0
                try:
                    parts = fs_str.split()
                    num = float(parts[0])
                    unit = parts[1].upper()
                    if unit == 'GB':
                        fs_val = num * 1024 * 1024 * 1024
                    elif unit == 'MB':
                        fs_val = num * 1024 * 1024
                    elif unit == 'KB':
                        fs_val = num * 1024
                    else:
                        fs_val = num
                except:
                    fs_val = 0
                
                dur_str = per_source_search_result['duration']
                dur_val = 0
                try:
                    parts = dur_str.split(':')
                    if len(parts) == 2:
                        dur_val = int(parts[0]) * 60 + int(parts[1])
                    elif len(parts) == 3:
                        dur_val = int(parts[0]) * 3600 + int(parts[1]) * 60 + int(parts[2])
                except:
                    dur_val = 0

                # First column: checkbox (store record_id in data)
                checkbox_item = QTableWidgetItem()
                checkbox_item.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled)
                row_key = song_key(per_source_search_result)
                checkbox_item.setCheckState(Qt.Checked if row_key in checked else Qt.Unchecked)
                checkbox_item.setData(Qt.UserRole + 1, row_key)
                checkbox_item.setData(Qt.UserRole, record_id)  # Store unique ID
                self.results_table.setItem(row, 0, checkbox_item)

                # Other columns
                items = [
                    (per_source_search_result['singers'], per_source_search_result['singers']),
                    (per_source_search_result['song_name'], per_source_search_result['song_name']),
                    (fs_str, fs_val),
                    (dur_str, dur_val),
                    (per_source_search_result['album'], per_source_search_result['album']),
                    (self.source_name(per_source_search_result['source']), per_source_search_result['source'])
                ]

                for column, (text, sort_val) in enumerate(items, start=1):
                    table_item = SortableTableWidgetItem(text, sort_val)
                    table_item.setTextAlignment(Qt.AlignLeft | Qt.AlignVCenter)
                    self.results_table.setItem(row, column, table_item)

                self.music_records[record_id] = per_source_search_result
                row += 1
        
        self.results_table.setSortingEnabled(True)
        self.results_table.horizontalHeader().setSortIndicatorShown(True)
        self.results_table.blockSignals(False)
        self.update_selection_count()
        self.save_session()

    def closeEvent(self, event):
        if self.search_active or self.download_active or self.local_match_worker is not None:
            self.label_task_info.setText('正在处理任务，请等待完成后再关闭窗口')
            event.ignore()
        else:
            self.index_timer.stop()
            if self.index_worker: self.index_worker.requestInterruption()
            page_stopped = self.music_page.shutdown()
            if not page_stopped or (self.index_worker and self.index_worker.isRunning()):
                self.label_task_info.setText('正在结束歌词请求，请稍候…')
                QTimer.singleShot(150, self.close)
                event.ignore()
                return
            self.player_bar.save_playback()
            self.player_bar.player.shutdown()
            self.schedule_session_save()
            self.session_timer.stop()
            self.save_session()
            self.settings['selected_sources'] = [cb.property('client_name') for cb in self.check_boxes if cb.isChecked()]
            self.save_settings()
            event.accept()


def main(instance=None):
    """Main entry point"""
    import multiprocessing
    multiprocessing.freeze_support()
    from single_instance import SingleInstance
    instance = instance or SingleInstance()
    if not instance.is_primary:
        instance.notify_existing()
        instance.close()
        return
    QApplication.setAttribute(Qt.AA_EnableHighDpiScaling, True)
    QApplication.setAttribute(Qt.AA_UseHighDpiPixmaps, True)
    app = QApplication(sys.argv)
    gui = MusicdlGUI()
    instance.attach(gui)
    gui.show()
    try:
        exit_code = app.exec_()
    finally:
        instance.close()
    log_app_exit()
    sys.exit(exit_code)


if __name__ == '__main__':
    main()
