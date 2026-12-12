"""Quiet, native Qt '留白' palette. No animated effects or web runtime."""


def get_stylesheet(is_dark=False):
    if is_dark:
        canvas, panel, field, ink, muted, border = '#18221d', '#1e2b24', '#233229', '#e5ede6', '#a3b4a8', '#35483c'
        hover, selected = '#2b3e32', '#344d3e'
    else:
        canvas, panel, field, ink, muted, border = '#fbfcfa', '#f3f6f1', '#ffffff', '#303b34', '#79867e', '#dfe5df'
        hover, selected = '#eff4ed', '#eaf0e9'
    blue, accent = '#557f6b', '#709782'
    return f'''
        QWidget {{ background: {canvas}; color: {ink};
            font-family: 'Microsoft YaHei UI', 'Segoe UI'; font-size: 13px; }}
        QLabel {{ background: transparent; }}
        QLabel#brandLabel {{ font-size: 16px; font-weight: bold; color: {blue}; padding: 12px 0; }}
        QLabel#pageTitle {{ font-size: 26px; font-weight: bold; }}
        QLabel#trackTitle {{ font-size: 21px; font-weight: bold; }}
        QLabel#eyebrow {{ color: {blue}; font-size: 12px; padding-top: 10px; }}
        QLabel#secondaryLabel {{ color: {muted}; font-size: 12px; }}
        QLabel#lyricsHeading {{ color: {muted}; font-size: 12px; font-weight: bold; }}
        QWidget#listeningPanel {{ border-left: 1px solid {border}; }}
        QWidget#listeningPanel QLabel, QWidget#listeningPanel QWidget {{ border: none; }}
        QListWidget#lyricsList {{ background: transparent; border: none; padding: 0; outline: none; }}
        QListWidget#lyricsList::item {{ background: transparent; border: none; padding: 7px 4px; }}
        QSplitter::handle {{ background: transparent; }}
        QSplitter::handle:hover {{ background: {selected}; }}
        QScrollBar:vertical {{ background: transparent; width: 9px; margin: 0; }}
        QScrollBar::handle:vertical {{ background: {border}; border-radius: 4px; min-height: 24px; }}
        QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
        QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: transparent; }}
        QGroupBox {{ background: {panel}; border: 1px solid {border};
            border-radius: 8px; margin-top: 10px; padding: 10px 8px 4px; }}
        QGroupBox::title {{ subcontrol-origin: margin; left: 12px;
            padding: 0 6px; color: {muted}; font-weight: bold; }}
        QPushButton {{ background: {panel}; border: 1px solid {border};
            border-radius: 6px; padding: 7px 14px; min-height: 22px; }}
        QPushButton:hover {{ background: {hover}; border-color: {accent}; }}
        QPushButton:focus {{ border: 2px solid {accent}; }}
        QPushButton:pressed {{ background: {selected}; }}
        QPushButton:disabled {{ color: {muted}; background: {field}; }}
        QPushButton#button_keyword, QPushButton#primaryButton {{
            background: {blue}; color: white; border: 1px solid {blue}; font-weight: bold; }}
        QPushButton#button_keyword:hover, QPushButton#primaryButton:hover {{ background: #668f79; }}
        QPushButton#quietButton {{ background: transparent; border: none; color: {muted}; }}
        QPushButton#quietButton:hover {{ background: {hover}; color: {ink}; }}
        QPushButton#navButton {{ background: transparent; border: none; border-radius: 0;
            border-bottom: 2px solid transparent; padding: 10px 14px; color: {muted}; }}
        QPushButton#navButton:checked {{ border-bottom-color: {blue}; color: {blue}; font-weight: bold; }}
        QPushButton#navButton:hover {{ background: {hover}; }}
        QPushButton#button_keyword:disabled, QPushButton#primaryButton:disabled {{
            background: {field}; color: {muted}; border-color: {border}; }}
        QLineEdit, QTextEdit, QListWidget {{ background: {field}; border: 1px solid {border};
            border-radius: 6px; padding: 7px; selection-background-color: {blue}; }}
        QLineEdit:focus, QTextEdit:focus {{ border: 1px solid {accent}; }}
        QListWidget::item {{ padding: 4px; }}
        QListWidget::item:selected {{ background: {selected}; color: {ink}; }}
        QTableWidget {{ background: {panel}; alternate-background-color: {field};
            border: 1px solid {border}; border-radius: 7px; gridline-color: {border};
            selection-background-color: {selected}; selection-color: {ink}; }}
        QTableWidget::item {{ padding: 6px; border-bottom: 1px solid {border}; }}
        QTableWidget#libraryTable {{ background: {canvas}; border: none; }}
        QTableWidget#libraryTable::item {{ padding: 10px 8px; }}
        QHeaderView::section {{ background: {field}; color: {muted}; padding: 9px 8px;
            border: none; border-bottom: 1px solid {border}; font-weight: bold; }}
        QProgressBar {{ background: {field}; border: 1px solid {border}; border-radius: 5px;
            text-align: center; min-height: 18px; }}
        QProgressBar::chunk {{ background: {blue}; border-radius: 4px; }}
        QCheckBox, QRadioButton {{ background: transparent; spacing: 7px; }}
        QCheckBox::indicator, QRadioButton::indicator {{ width: 17px; height: 17px; }}
        QTabWidget::pane {{ border: none; border-top: 1px solid {border}; }}
        QTabBar::tab {{ padding: 9px 14px; background: {field}; }}
        QTabBar::tab:selected {{ background: {selected}; }}
        QWidget#playerBar {{ background: {panel}; border: 1px solid {border}; border-radius: 8px; }}
        QWidget#playerBar QLabel {{ border: none; background: transparent; }}
        QSlider::groove:horizontal {{ height: 5px; background: {border}; border-radius: 2px; }}
        QSlider::sub-page:horizontal {{ background: {blue}; border-radius: 2px; }}
        QSlider::handle:horizontal {{ width: 12px; margin: -4px 0; background: {accent}; border-radius: 6px; }}
        QToolTip {{ background: {panel}; color: {ink}; border: 1px solid {border}; padding: 5px; }}
    '''
