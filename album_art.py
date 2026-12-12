"""A single, scaled cover image or quiet painted placeholder; no animation."""
from PyQt5.QtCore import Qt, QRectF, QBuffer, QIODevice, QSize
from PyQt5.QtGui import QPainter, QColor, QPen, QFont, QImageReader, QPixmap
from PyQt5.QtWidgets import QWidget
from mutagen import File as AudioFile


class AlbumArt(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.title = '音乐'
        self.pixmap = None
        self.dark = False
        self.setMinimumSize(190, 190)
        self.setMaximumHeight(240)

    def set_track(self, path, title):
        self.title = title or '音乐'
        self.pixmap = None
        try:
            audio = AudioFile(path)
            data = None
            if audio is not None:
                if getattr(audio, 'pictures', None):
                    data = audio.pictures[0].data
                elif audio.tags:
                    if audio.tags.get('covr'):
                        data = bytes(audio.tags['covr'][0])
                    else:
                        picture = next((value for value in audio.tags.values() if getattr(value, 'FrameID', '') == 'APIC'), None)
                        if picture: data = picture.data
            if data and len(data) <= 8 * 1024 * 1024:
                buffer = QBuffer()
                buffer.setData(data)
                buffer.open(QIODevice.ReadOnly)
                reader = QImageReader(buffer)
                reader.setScaledSize(reader.size().scaled(QSize(440, 440), Qt.KeepAspectRatio))
                image = reader.read()
                if not image.isNull(): self.pixmap = QPixmap.fromImage(image)
        except Exception:
            pass
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        side = min(self.width(), self.height())
        rect = QRectF((self.width() - side) / 2, 0, side, side)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor('#283c34' if self.dark else '#dce7dc'))
        painter.drawRoundedRect(rect, 7, 7)
        if self.pixmap:
            scaled = self.pixmap.scaled(int(side), int(side), Qt.KeepAspectRatio, Qt.SmoothTransformation)
            painter.drawPixmap(int(rect.center().x() - scaled.width()/2), int(rect.center().y() - scaled.height()/2), scaled)
        else:
            painter.setPen(QPen(QColor('#587564' if self.dark else '#bacdbd'), 1))
            for ratio in (.78, .56, .34):
                radius = side * ratio
                painter.drawEllipse(QRectF(rect.x() + side*.56 - radius/2, side*.62 - radius/2, radius, radius))
            painter.setPen(QColor('#dce9df' if self.dark else '#557262'))
            painter.setFont(QFont('Microsoft YaHei UI', 23))
            painter.drawText(rect.adjusted(14, 0, -14, 0), Qt.AlignCenter, self.title[:4])
