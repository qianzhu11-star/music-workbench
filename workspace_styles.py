"""Blue-grey palette for the music workspace."""


def get_stylesheet(is_dark=False):
    if is_dark:
        canvas, panel, field, ink, muted, border = '#162738', '#1e3246', '#243b51', '#e5edf6', '#a3b5c8', '#38516a'
        hover, selected = '#2c4760', '#304f73'
    else:
        canvas, panel, field, ink, muted, border = '#eef3f8', '#ffffff', '#f6f9fc', '#23394d', '#637a91', '#cfdae6'
        hover, selected = '#e4edf7', '#dce9fc'
    blue, accent = '#3465c5', '#6395e6'
    return f'''
        QWidget {{ background: {canvas}; color: {ink};
            font-family: 'Microsoft YaHei UI', 'Segoe UI'; font-size: 13px; }}
        QLabel {{ background: transparent; }}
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
        QPushButton#button_keyword:hover, QPushButton#primaryButton:hover {{ background: #4676d3; }}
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
        QHeaderView::section {{ background: {field}; color: {muted}; padding: 9px 8px;
            border: none; border-bottom: 1px solid {border}; font-weight: bold; }}
        QProgressBar {{ background: {field}; border: 1px solid {border}; border-radius: 5px;
            text-align: center; min-height: 18px; }}
        QProgressBar::chunk {{ background: #238c91; border-radius: 4px; }}
        QCheckBox, QRadioButton {{ background: transparent; spacing: 7px; }}
        QCheckBox::indicator, QRadioButton::indicator {{ width: 17px; height: 17px; }}
        QTabWidget::pane {{ border: 1px solid {border}; }}
        QTabBar::tab {{ padding: 9px 14px; background: {field}; }}
        QTabBar::tab:selected {{ background: {selected}; }}
        QWidget#playerBar {{ background: {panel}; border: 1px solid {border}; border-radius: 8px; }}
        QWidget#playerBar QLabel {{ border: none; background: transparent; }}
        QSlider::groove:horizontal {{ height: 5px; background: {border}; border-radius: 2px; }}
        QSlider::sub-page:horizontal {{ background: #238c91; border-radius: 2px; }}
        QSlider::handle:horizontal {{ width: 12px; margin: -4px 0; background: {accent}; border-radius: 6px; }}
        QToolTip {{ background: {panel}; color: {ink}; border: 1px solid {border}; padding: 5px; }}
    '''
