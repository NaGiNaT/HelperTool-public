import os

from PyQt5.QtCore import Qt, QPropertyAnimation, QEasingCurve, pyqtProperty, QSize, QRectF
from PyQt5.QtGui import QColor, QFont, QPainter, QPen, QLinearGradient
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
        self.setMouseTracking(True)
        self.setAttribute(Qt.WA_AlwaysShowToolTips, True)
        self._total = None
        self.setToolTip("Всего запускали: нет данных")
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
        self._total = total
        if total is None:
            self.setToolTip("Всего запускали: нет данных")
        else:
            self.setToolTip(f"Всего запускали: {total}")
        text = f"{online} онлайн"
        self.setFixedWidth(self.fontMetrics().horizontalAdvance(text) + 42)
        self.update()

    def set_unavailable(self):
        self.setToolTip("Всего запускали: нет данных")

    def enterEvent(self, event):
        window = self.window()
        if window is not None and hasattr(window, "show_widget_tooltip"):
            window.show_widget_tooltip(self)
        super().enterEvent(event)

    def leaveEvent(self, event):
        window = self.window()
        if window is not None and hasattr(window, "hide_widget_tooltip"):
            window.hide_widget_tooltip()
        super().leaveEvent(event)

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


def _mix_color(start, end, amount):
    amount = max(0.0, min(1.0, amount))
    return QColor(
        int(start.red() + (end.red() - start.red()) * amount),
        int(start.green() + (end.green() - start.green()) * amount),
        int(start.blue() + (end.blue() - start.blue()) * amount),
    )


def _luma(color):
    return 0.299 * color.red() + 0.587 * color.green() + 0.114 * color.blue()


def _label_color(fill):
    if _luma(fill) > 168:
        return QColor("#1A1A1A")
    return QColor("white")


class UpdateButton(QPushButton):
    """Theme-gradient button whose outline pulses when an update is available."""

    def __init__(self, parent=None):
        super().__init__("Обновить", parent)
        self.setFixedSize(96, 22)
        self.setCursor(Qt.PointingHandCursor)
        self.setFlat(True)
        self.setAttribute(Qt.WA_Hover, True)
        self.setStyleSheet(
            "QPushButton { background: transparent; border: none; color: white; "
            "padding: 0; margin: 0; font-size: 12px; font-weight: 400; }"
        )
        font = QFont("Segoe UI")
        font.setPixelSize(12)
        font.setWeight(QFont.Normal)
        font.setBold(False)
        self.setFont(font)
        self._theme = None
        self._pulse = 0.0
        self._attention = False

        self._pulse_anim = QPropertyAnimation(self, b"pulse", self)
        self._pulse_anim.setDuration(1600)
        self._pulse_anim.setStartValue(0.0)
        self._pulse_anim.setKeyValueAt(0.5, 1.0)
        self._pulse_anim.setEndValue(0.0)
        self._pulse_anim.setEasingCurve(QEasingCurve.InOutSine)
        self._pulse_anim.setLoopCount(-1)

    def get_pulse(self):
        return self._pulse

    def set_pulse(self, value):
        self._pulse = float(value)
        self.update()

    pulse = pyqtProperty(float, get_pulse, set_pulse)

    def apply_theme(self, theme):
        self._theme = theme
        font = QFont("Segoe UI")
        font.setPixelSize(12)
        font.setWeight(QFont.Normal)
        font.setBold(False)
        self.setFont(font)
        self.update()

    def start_attention(self):
        self._attention = True
        if self._pulse_anim.state() != QPropertyAnimation.Running:
            self._pulse_anim.start()
        self.update()

    def stop_attention(self):
        self._attention = False
        self._pulse_anim.stop()
        self._pulse = 0.0
        self.update()

    def enterEvent(self, event):
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        outer = QRectF(self.rect()).adjusted(0.7, 0.7, -0.7, -0.7)
        fill_rect = outer.adjusted(1.6, 1.6, -1.6, -1.6)
        fill_radius = fill_rect.height() / 2.0
        outer_radius = outer.height() / 2.0

        if not self._theme:
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor("#22D3EE"))
            painter.drawRoundedRect(fill_rect, fill_radius, fill_radius)
            painter.setFont(self.font())
            painter.setPen(QColor("white"))
            painter.drawText(self.rect(), Qt.AlignCenter, self.text())
            return

        primary = QColor(self._theme["primary"])
        hover = QColor(self._theme["primary_hover"])
        pressed = QColor(self._theme["primary_pressed"])
        bright = _mix_color(hover, QColor("white"), 0.28)
        pulse = self._pulse if self._attention and self.isEnabled() else 0.0

        if not self.isEnabled():
            left = QColor(primary)
            right = QColor(hover)
            left.setAlpha(170)
            right.setAlpha(170)
        elif self.isDown():
            left = pressed
            right = primary
        elif self.underMouse():
            left = hover
            right = bright
        else:
            left = primary
            right = hover

        gradient = QLinearGradient(fill_rect.topLeft(), fill_rect.bottomRight())
        gradient.setColorAt(0.0, left)
        gradient.setColorAt(1.0, right)

        painter.setPen(Qt.NoPen)
        painter.setBrush(gradient)
        painter.drawRoundedRect(fill_rect, fill_radius, fill_radius)

        highlight = QLinearGradient(fill_rect.topLeft(), fill_rect.bottomLeft())
        highlight.setColorAt(0.0, QColor(255, 255, 255, 38))
        highlight.setColorAt(0.45, QColor(255, 255, 255, 0))
        painter.setBrush(highlight)
        painter.drawRoundedRect(fill_rect, fill_radius, fill_radius)

        if self._attention and self.isEnabled():
            glow = QColor(bright)
            glow.setAlpha(int(20 + 80 * pulse))
            painter.setPen(QPen(glow, 2.2))
            painter.setBrush(Qt.NoBrush)
            painter.drawRoundedRect(outer, outer_radius, outer_radius)

            border = QColor(bright)
            border.setAlpha(int(70 + 170 * pulse))
            painter.setPen(QPen(border, 1.05 + 0.55 * pulse))
            painter.drawRoundedRect(
                fill_rect.adjusted(-0.5, -0.5, 0.5, 0.5),
                fill_radius + 0.5,
                fill_radius + 0.5,
            )

        sample = _mix_color(left, right, 0.5)
        text_color = _label_color(sample)
        if not self.isEnabled():
            text_color.setAlpha(210)
        painter.setFont(self.font())
        painter.setPen(text_color)
        painter.drawText(self.rect(), Qt.AlignCenter, self.text())
