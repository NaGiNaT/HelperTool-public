import os

from PyQt5.QtCore import Qt, QPropertyAnimation, QEasingCurve, pyqtProperty, QSize
from PyQt5.QtGui import QColor, QPainter, QPen
from PyQt5.QtWidgets import QWidget, QVBoxLayout, QLabel, QFrame, QHBoxLayout, QPushButton


class ThemedToolTip(QLabel):
    def __init__(self):
        super().__init__(None, Qt.ToolTip | Qt.FramelessWindowHint | Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self._theme = None

    def show_for(self, text, global_pos, theme):
        self._theme = theme
        self.setText(text)
        font = self.font()
        font.setPointSize(9)
        self.setFont(font)
        metrics = self.fontMetrics()
        self.resize(metrics.horizontalAdvance(text) + 20, metrics.height() + 12)
        self.move(global_pos.x() + 12, global_pos.y() + 18)
        self.show()
        self.update()

    def paintEvent(self, event):
        if not self._theme:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setBrush(QColor(self._theme["secondary"]))
        painter.setPen(QPen(QColor(self._theme["secondary_hover"]), 1))
        painter.drawRoundedRect(self.rect().adjusted(1, 1, -2, -2), 7, 7)
        painter.setPen(QColor(self._theme["text"]))
        painter.drawText(self.rect(), Qt.AlignCenter, self.text())


class OnlineBadge(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._theme = None
        self._online = None
        self._pulse = 0.35
        self.setFixedHeight(26)
        self.setFixedWidth(112)
        self.setToolTip("Всего запускали: —")
        self._animation = QPropertyAnimation(self, b"pulse", self)
        self._animation.setDuration(1100)
        self._animation.setStartValue(0.35)
        self._animation.setEndValue(1.0)
        self._animation.setEasingCurve(QEasingCurve.InOutSine)
        self._animation.setLoopCount(-1)
        self._animation.start()

    def get_pulse(self):
        return self._pulse

    def set_pulse(self, value):
        self._pulse = value
        self.update()

    pulse = pyqtProperty(float, get_pulse, set_pulse)

    def set_counts(self, online, total):
        self._online = online
        self.setToolTip(f"Всего запускали: {total}")
        text = f"{online} онлайн"
        self.setFixedWidth(self.fontMetrics().horizontalAdvance(text) + 42)
        self.update()

    def apply_theme(self, theme):
        self._theme = theme
        self.update()

    def paintEvent(self, event):
        if not self._theme:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(QPen(QColor(self._theme["secondary_hover"]), 1))
        painter.setBrush(QColor(self._theme["secondary"]))
        painter.drawRoundedRect(self.rect().adjusted(1, 1, -2, -2), 12, 12)

        dot = QColor(self._theme["success"])
        glow = QColor(dot)
        glow.setAlpha(int(90 * self._pulse))
        painter.setPen(Qt.NoPen)
        painter.setBrush(glow)
        painter.drawEllipse(10, 6, 14, 14)
        painter.setBrush(dot)
        painter.drawEllipse(13, 9, 8, 8)

        painter.setPen(QColor(self._theme["text"]))
        text = "— онлайн" if self._online is None else f"{self._online} онлайн"
        painter.drawText(self.rect().adjusted(30, 0, -12, 0), Qt.AlignVCenter | Qt.AlignLeft, text)


class StatCard(QFrame):
    def __init__(self, title, flash_color, parent=None):
        super().__init__(parent)
        self.flash_color = QColor(flash_color)
        self._glow = 0.0
        self.setObjectName("statCard")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 10, 14, 10)
        layout.setSpacing(2)
        self.title_label = QLabel(title)
        self.value_label = QLabel("0")
        self.value_label.setAlignment(Qt.AlignLeft)
        layout.addWidget(self.title_label)
        layout.addWidget(self.value_label)
        self._animation = QPropertyAnimation(self, b"glow", self)
        self._animation.setDuration(700)
        self._animation.setEasingCurve(QEasingCurve.OutCubic)

    def get_glow(self):
        return self._glow

    def set_glow(self, value):
        self._glow = value
        self.update()

    glow = pyqtProperty(float, get_glow, set_glow)

    def set_value(self, value):
        previous = self.value_label.text()
        self.value_label.setText(str(value))
        if previous != str(value) and previous != "0":
            self._animation.stop()
            self._animation.setStartValue(1.0)
            self._animation.setEndValue(0.0)
            self._animation.start()
        elif previous != str(value):
            self._animation.stop()
            self._animation.setStartValue(1.0)
            self._animation.setEndValue(0.0)
            self._animation.start()

    def apply_theme(self, theme):
        self.setStyleSheet(
            f"QFrame#statCard {{ background: {theme['secondary']}; border: 1px solid {theme['secondary_hover']}; border-radius: 12px; }}"
        )
        self.title_label.setStyleSheet(
            f"color: {theme['text_secondary']}; background: transparent; font-size: 12px; padding: 0;"
        )
        self.value_label.setStyleSheet(
            f"color: {theme['text']}; background: transparent; font-size: 26px; font-weight: 700; padding: 0;"
        )

    def paintEvent(self, event):
        super().paintEvent(event)
        if self._glow <= 0:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        color = QColor(self.flash_color)
        color.setAlpha(int(140 * self._glow))
        painter.setPen(QPen(color, 2))
        painter.setBrush(Qt.NoBrush)
        painter.drawRoundedRect(self.rect().adjusted(1, 1, -2, -2), 12, 12)


class ToggleSwitch(QWidget):
    def __init__(self, text, parent=None):
        super().__init__(parent)
        self._checked = True
        self._theme = None
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 4, 0, 4)
        self.label = QLabel(text)
        self.switch = _SwitchControl(self)
        self.switch.clicked.connect(self._toggle)
        layout.addWidget(self.label, 1)
        layout.addWidget(self.switch)

    def _toggle(self):
        self.setChecked(not self._checked)

    def isChecked(self):
        return self._checked

    def setChecked(self, checked):
        self._checked = bool(checked)
        self.switch.setChecked(self._checked)

    def apply_theme(self, theme):
        self._theme = theme
        self.label.setStyleSheet(f"color: {theme['text']}; background: transparent; font-size: 14px;")
        self.switch.apply_theme(theme)


class _SwitchControl(QWidget):
    from PyQt5.QtCore import pyqtSignal
    clicked = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._checked = True
        self._theme = {"primary": "#FF7F50", "secondary_hover": "#585B70", "background": "#2B2C34"}
        self.setFixedSize(QSize(46, 26))
        self.setCursor(Qt.PointingHandCursor)

    def setChecked(self, checked):
        self._checked = bool(checked)
        self.update()

    def apply_theme(self, theme):
        self._theme = theme
        self.update()

    def mousePressEvent(self, event):
        self.clicked.emit()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        track = QColor(self._theme["primary"] if self._checked else self._theme["secondary_hover"])
        painter.setPen(Qt.NoPen)
        painter.setBrush(track)
        painter.drawRoundedRect(self.rect(), 13, 13)
        knob_x = 23 if self._checked else 3
        painter.setBrush(QColor("#FFFFFF"))
        painter.drawEllipse(knob_x, 3, 20, 20)


class QueueCard(QFrame):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.job_id = ""
        self.setObjectName("queueCard")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(12)
        self.thumb_label = QLabel()
        self.thumb_label.setFixedSize(128, 72)
        self.thumb_label.setAlignment(Qt.AlignCenter)
        layout.addWidget(self.thumb_label)
        text = QVBoxLayout()
        text.setSpacing(2)
        self.title_label = QLabel()
        self.meta_label = QLabel()
        self.reason_label = QLabel()
        self.reason_label.setWordWrap(True)
        self.detail_label = QLabel()
        text.addWidget(self.title_label)
        text.addWidget(self.meta_label)
        text.addWidget(self.reason_label)
        text.addWidget(self.detail_label)
        layout.addLayout(text, 1)
        self.stop_btn = QPushButton("Остановить")
        self.stop_btn.setFixedWidth(110)
        self.stop_btn.setToolTip("Остановить отправку этого скриншота")
        layout.addWidget(self.stop_btn, 0, Qt.AlignTop)

    def set_thumbnail(self, path, theme, rejected=False):
        from PyQt5.QtGui import QPixmap
        if path and os.path.exists(path):
            pixmap = QPixmap(path)
            self.thumb_label.setPixmap(pixmap.scaled(128, 72, Qt.KeepAspectRatio, Qt.SmoothTransformation))
            self.thumb_label.setText("")
        else:
            self.thumb_label.setPixmap(QPixmap())
            self.thumb_label.setText("Нет кадра")
        fade = "color: #8A8F9C;" if rejected else f"color: {theme['text_secondary']};"
        self.thumb_label.setStyleSheet(
            f"background: {theme['background']}; {fade} border-radius: 8px;"
        )
        self.thumb_label.setGraphicsEffect(None)
        if rejected:
            from PyQt5.QtWidgets import QGraphicsOpacityEffect
            effect = QGraphicsOpacityEffect(self.thumb_label)
            effect.setOpacity(0.35)
            self.thumb_label.setGraphicsEffect(effect)

    def apply_theme(self, theme, status=""):
        rejected = status == "rejected"
        accent = theme["secondary_hover"]
        background = theme["secondary"]
        if status == "sent":
            accent = theme["success"]
        elif status == "failed":
            accent = theme["error"]
        elif status == "retry":
            accent = theme["warning"]
        elif rejected:
            accent = theme["text_secondary"]
            background = theme["background"]
        color = theme["text_secondary"] if rejected else theme["text"]
        detail = theme["text_secondary"]
        if status == "sent":
            detail = theme["success"]
        elif status == "failed":
            detail = theme["error"]
        elif status == "retry":
            detail = theme["warning"]
        elif rejected:
            detail = theme["text_secondary"]
        self.setStyleSheet(
            f"QFrame#queueCard {{ background: {background}; border: 1px solid {accent}; border-radius: 10px; }}"
        )
        self.title_label.setStyleSheet(f"color: {color}; background: transparent; font-size: 14px; font-weight: 600;")
        self.meta_label.setStyleSheet(f"color: {color}; background: transparent; font-size: 12px;")
        self.reason_label.setStyleSheet(f"color: {theme['text_secondary']}; background: transparent; font-size: 12px;")
        self.detail_label.setStyleSheet(f"color: {detail}; background: transparent; font-size: 12px; font-weight: 600;")
