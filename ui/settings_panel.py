import os
import time

from PyQt5.QtCore import Qt, QThread, pyqtSignal, QPropertyAnimation, QEasingCurve, pyqtProperty, QRectF
from PyQt5.QtGui import QColor, QPainter, QPen, QFont
from PyQt5.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QLineEdit,
    QComboBox, QSlider, QFileDialog, QStackedWidget, QFrame, QScrollArea,
    QGraphicsOpacityEffect,
)

from core.paths import SCREENSHOTS_DIR
from core.settings import load_settings, save_settings, update_settings
from domain.worker_client import DeliveryError, send_vk_message
from ui.panel_widgets import ToggleSwitch
from ui.theme_manager import AVAILABLE_THEMES


TEST_COOLDOWN_SEC = 30


def settings_ready(settings=None) -> bool:
    settings = settings or load_settings()
    if not settings.nick or not settings.logs or not os.path.exists(settings.logs):
        return False
    if (settings.platform or "telegram") == "vk":
        return bool(settings.vk_user_id and str(settings.vk_user_id).isdigit())
    return bool(settings.bot_id and ":" in settings.bot_id and settings.chat_id and str(settings.chat_id).isdigit())


def resolve_logs_path(logs_type: str, custom_path: str) -> str:
    if logs_type == "Свой путь":
        return custom_path.strip()
    username = os.getlogin()
    if logs_type == "Staff Minigames":
        return f"C:\\Users\\{username}\\.cristalix\\updates\\Minigames-staging-java21\\logs\\latest.log"
    return f"C:\\Users\\{username}\\.cristalix\\updates\\Minigames\\logs\\latest.log"


class _TestSendThread(QThread):
    finished_signal = pyqtSignal(bool, str)

    def __init__(self, platform, bot_id, chat_id, vk_user_id):
        super().__init__()
        self.platform = platform
        self.bot_id = bot_id
        self.chat_id = chat_id
        self.vk_user_id = vk_user_id

    def run(self):
        try:
            if self.platform == "vk":
                send_vk_message(self.vk_user_id, "HelperTool: тестовое сообщение")
            else:
                import telebot
                bot = telebot.TeleBot(self.bot_id)
                bot.send_message(int(self.chat_id), "HelperTool: тестовое сообщение")
            self.finished_signal.emit(True, "[SUCCESS] Тестовое сообщение отправлено.")
        except DeliveryError as error:
            self.finished_signal.emit(False, f"[ERROR] {error}")
        except Exception:
            self.finished_signal.emit(False, "[ERROR] Не удалось отправить тестовое сообщение.")


class SettingsTabs(QWidget):
    changed = pyqtSignal(int)

    def __init__(self, titles, parent=None):
        super().__init__(parent)
        self.titles = titles
        self.index = 0
        self.hover = -1
        self._theme = None
        self._indicator = 0.0
        self.setFixedHeight(52)
        self.setMouseTracking(True)
        self._animation = QPropertyAnimation(self, b"indicator", self)
        self._animation.setDuration(220)
        self._animation.setEasingCurve(QEasingCurve.OutCubic)

    def get_indicator(self):
        return self._indicator

    def set_indicator(self, value):
        self._indicator = value
        self.update()

    indicator = pyqtProperty(float, get_indicator, set_indicator)

    def apply_theme(self, theme):
        self._theme = theme
        self.update()

    def set_index(self, index):
        if index == self.index:
            return
        self.index = index
        self._animation.stop()
        self._animation.setStartValue(self._indicator)
        self._animation.setEndValue(float(index))
        self._animation.start()
        self.changed.emit(index)

    def _tab_rect(self, index):
        width = self.width() / max(1, len(self.titles))
        return QRectF(index * width + 4, 4, width - 8, self.height() - 8)

    def mouseMoveEvent(self, event):
        self.hover = self._index_at(event.pos().x())
        self.update()

    def leaveEvent(self, event):
        self.hover = -1
        self.update()

    def mousePressEvent(self, event):
        index = self._index_at(event.pos().x())
        if index >= 0:
            self.set_index(index)

    def _index_at(self, x):
        if self.width() <= 0:
            return -1
        index = int(x / (self.width() / len(self.titles)))
        return index if 0 <= index < len(self.titles) else -1

    def paintEvent(self, event):
        if not self._theme:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(self._theme["secondary"]))
        painter.drawRoundedRect(self.rect(), 14, 14)

        slot = self.width() / len(self.titles)
        pill = QRectF(self._indicator * slot + 4, 4, slot - 8, self.height() - 8)
        painter.setBrush(QColor(self._theme["primary"]))
        painter.drawRoundedRect(pill, 11, 11)

        font = QFont("Segoe UI")
        font.setPixelSize(15)
        for index, title in enumerate(self.titles):
            rect = self._tab_rect(index)
            font.setBold(index == self.index)
            painter.setFont(font)
            if index == self.index:
                painter.setPen(QColor("#FFFFFF"))
            elif index == self.hover:
                painter.setPen(QColor(self._theme["text"]))
            else:
                painter.setPen(QColor(self._theme["text_secondary"]))
            painter.drawText(rect, Qt.AlignCenter, title)


class SettingsPanel(QWidget):
    def __init__(self, main_window):
        super().__init__(main_window)
        self.main_window = main_window
        self._last_test_at = 0.0
        self._test_thread = None

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(12)

        header = QHBoxLayout()
        title = QLabel("Настройки")
        title.setObjectName("settingsTitle")
        header.addWidget(title)
        header.addStretch()
        root.addLayout(header)

        self.nav = SettingsTabs(["Основные", "Бот", "Скриншоты", "Звуки", "Оформление"])
        self.nav.changed.connect(self._show_section)
        root.addWidget(self.nav)

        self.card = QFrame()
        self.card.setObjectName("settingsCard")
        card_layout = QVBoxLayout(self.card)
        card_layout.setContentsMargins(18, 16, 18, 16)
        self.pages = QStackedWidget()
        self.pages.addWidget(self._wrap(self._general_page()))
        self.pages.addWidget(self._wrap(self._bot_page()))
        self.pages.addWidget(self._wrap(self._screenshots_page()))
        self.pages.addWidget(self._wrap(self._sounds_page()))
        self.pages.addWidget(self._wrap(self._appearance_page()))
        card_layout.addWidget(self.pages)
        root.addWidget(self.card, 1)

        self.error_host = QWidget()
        self.error_host.setFixedHeight(40)
        error_layout = QVBoxLayout(self.error_host)
        error_layout.setContentsMargins(0, 0, 0, 0)
        error_layout.setSpacing(0)
        self.error_label = QLabel("")
        self.error_label.setWordWrap(False)
        self.error_label.setFixedHeight(40)
        self.error_label.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self.error_label.setVisible(False)
        error_layout.addWidget(self.error_label)
        root.addWidget(self.error_host)

        buttons = QHBoxLayout()
        buttons.addStretch()
        self.cancel_btn = QPushButton("Отмена")
        self.save_btn = QPushButton("Сохранить")
        self.cancel_btn.setToolTip("Закрыть настройки без сохранения")
        self.save_btn.setToolTip("Сохранить настройки и применить их сразу")
        self.cancel_btn.clicked.connect(self.cancel)
        self.save_btn.clicked.connect(self.save)
        buttons.addWidget(self.cancel_btn)
        buttons.addWidget(self.save_btn)
        root.addLayout(buttons)

        self.reload()

    def _wrap(self, page):
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setWidget(page)
        return scroll

    def _page(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        return page, layout

    def _general_page(self):
        page, layout = self._page()
        layout.addWidget(QLabel("Никнейм"))
        self.nick_input = QLineEdit()
        layout.addWidget(self.nick_input)
        layout.addWidget(QLabel("Клиент"))
        self.logs_combo = QComboBox()
        self.logs_combo.addItems(["Minigames", "Staff Minigames", "Свой путь"])
        self.logs_combo.currentTextChanged.connect(self._on_logs_type_changed)
        layout.addWidget(self.logs_combo)
        custom = QHBoxLayout()
        self.custom_logs_input = QLineEdit()
        self.custom_logs_input.setPlaceholderText("Полный путь до latest.log")
        browse = QPushButton("...")
        browse.setFixedWidth(36)
        browse.setToolTip("Выбрать файл latest.log")
        browse.clicked.connect(self._browse_logs)
        custom.addWidget(self.custom_logs_input, 1)
        custom.addWidget(browse)
        self.custom_logs_widget = QWidget()
        self.custom_logs_widget.setLayout(custom)
        layout.addWidget(self.custom_logs_widget)
        layout.addStretch()
        return page

    def _bot_page(self):
        page, layout = self._page()
        layout.addWidget(QLabel("Платформа"))
        self.platform_combo = QComboBox()
        self.platform_combo.addItems(["Telegram", "ВКонтакте"])
        self.platform_combo.currentTextChanged.connect(self._on_platform_changed)
        layout.addWidget(self.platform_combo)
        self.bot_id_input = QLineEdit()
        self.bot_id_input.setPlaceholderText("Token Bot")
        self.chat_id_input = QLineEdit()
        self.chat_id_input.setPlaceholderText("TG ID")
        self.vk_id_input = QLineEdit()
        self.vk_id_input.setPlaceholderText("VK ID")
        self.telegram_box = QWidget()
        telegram_layout = QVBoxLayout(self.telegram_box)
        telegram_layout.setContentsMargins(0, 0, 0, 0)
        telegram_layout.addWidget(QLabel("Token Bot"))
        telegram_layout.addWidget(self.bot_id_input)
        telegram_layout.addWidget(QLabel("TG ID"))
        telegram_layout.addWidget(self.chat_id_input)
        self.vk_box = QWidget()
        vk_layout = QVBoxLayout(self.vk_box)
        vk_layout.setContentsMargins(0, 0, 0, 0)
        vk_layout.addWidget(QLabel("VK ID"))
        vk_layout.addWidget(self.vk_id_input)
        layout.addWidget(self.telegram_box)
        layout.addWidget(self.vk_box)
        self.test_btn = QPushButton("Отправить тестовое сообщение")
        self.test_btn.setToolTip("Отправить тестовое сообщение текущему получателю")
        self.test_btn.clicked.connect(self._send_test)
        layout.addWidget(self.test_btn)
        layout.addStretch()
        return page

    def _screenshots_page(self):
        page, layout = self._page()
        layout.addWidget(QLabel("Задержка скриншота"))
        delay_row = QHBoxLayout()
        self.delay_slider = QSlider(Qt.Horizontal)
        self.delay_slider.setMinimum(1)
        self.delay_slider.setMaximum(10)
        self.delay_slider.valueChanged.connect(self._on_delay_changed)
        self.delay_label = QLabel("0.7 сек")
        delay_row.addWidget(self.delay_slider, 1)
        delay_row.addWidget(self.delay_label)
        layout.addLayout(delay_row)
        self.bind_card = QFrame()
        self.bind_card.setObjectName("bindCard")
        bind_layout = QVBoxLayout(self.bind_card)
        bind_layout.setContentsMargins(14, 12, 14, 12)
        bind_layout.setSpacing(6)
        bind_caption = QLabel("Бинд скриншота")
        self.bind_value = QLabel("Не задан")
        self.bind_hint = QLabel("Текущая клавиша для ручного скриншота")
        self.bind_btn = QPushButton("Изменить бинд скриншота")
        self.bind_btn.setToolTip("Назначить клавишу для ручного скриншота")
        self.bind_btn.clicked.connect(self.main_window._start_binding)
        bind_layout.addWidget(bind_caption)
        bind_layout.addWidget(self.bind_value)
        bind_layout.addWidget(self.bind_hint)
        bind_layout.addWidget(self.bind_btn)
        layout.addWidget(self.bind_card)
        open_btn = QPushButton("Открыть папку скриншотов")
        open_btn.setToolTip("Открыть папку сохранённых скриншотов")
        open_btn.clicked.connect(self._open_screenshots)
        layout.addWidget(open_btn)
        layout.addStretch()
        return page

    def _sounds_page(self):
        page, layout = self._page()
        self.sound_capture = ToggleSwitch("Звук создания скриншота")
        self.sound_success = ToggleSwitch("Звук успешной отправки")
        self.sound_error = ToggleSwitch("Звук ошибки отправки")
        for checkbox in (self.sound_capture, self.sound_success, self.sound_error):
            layout.addWidget(checkbox)
        layout.addStretch()
        return page

    def _appearance_page(self):
        page, layout = self._page()
        layout.addWidget(QLabel("Тема"))
        self.theme_combo = QComboBox()
        self.theme_combo.addItems(AVAILABLE_THEMES)
        layout.addWidget(self.theme_combo)
        layout.addWidget(QLabel("Режим журнала"))
        self.log_mode_combo = QComboBox()
        self.log_mode_combo.addItems(["Все логи", "Только чат"])
        layout.addWidget(self.log_mode_combo)
        layout.addStretch()
        return page

    def _show_section(self, index):
        if index < 0:
            return
        self.pages.setCurrentIndex(index)
        effect = QGraphicsOpacityEffect(self.pages)
        self.pages.setGraphicsEffect(effect)
        animation = QPropertyAnimation(effect, b"opacity", self.pages)
        animation.setDuration(180)
        animation.setStartValue(0.35)
        animation.setEndValue(1.0)
        animation.start()
        self._page_animation = animation

    def _on_logs_type_changed(self, logs_type):
        self.custom_logs_widget.setVisible(logs_type == "Свой путь")

    def _on_platform_changed(self, platform_name):
        telegram = platform_name == "Telegram"
        self.telegram_box.setVisible(telegram)
        self.vk_box.setVisible(not telegram)

    def _on_delay_changed(self, value):
        self.delay_label.setText(f"{value / 10:.1f} сек")

    def _browse_logs(self):
        path, _ = QFileDialog.getOpenFileName(self, "Выберите latest.log", "", "Log files (*.log);;All files (*.*)")
        if path:
            self.custom_logs_input.setText(path)

    def _open_screenshots(self):
        os.makedirs(SCREENSHOTS_DIR, exist_ok=True)
        os.startfile(SCREENSHOTS_DIR)

    def apply_theme(self):
        theme = self.main_window.themes[self.main_window.current_theme]
        self.nav.apply_theme(theme)
        self.card.setStyleSheet(
            f"QFrame#settingsCard {{ background: {theme['secondary']}; border: 1px solid {theme['secondary_hover']}; border-radius: 16px; }}"
        )
        for checkbox in (self.sound_capture, self.sound_success, self.sound_error):
            checkbox.apply_theme(theme)
        self.bind_card.setStyleSheet(
            f"QFrame#bindCard {{ background: {theme['background']}; border: 1px solid {theme['secondary_hover']}; border-radius: 12px; }}"
        )
        self.bind_value.setStyleSheet(
            f"color: {theme['text']}; background: transparent; font-size: 22px; font-weight: 700; padding: 0;"
        )
        self.bind_hint.setStyleSheet(
            f"color: {theme['text_secondary']}; background: transparent; font-size: 12px; padding: 0;"
        )

    def reload(self):
        settings = load_settings()
        self.nick_input.setText(settings.nick or "")
        logs_path = settings.logs or ""
        username = os.getlogin()
        minigames = f"C:\\Users\\{username}\\.cristalix\\updates\\Minigames\\logs\\latest.log"
        staff = f"C:\\Users\\{username}\\.cristalix\\updates\\Minigames-staging-java21\\logs\\latest.log"
        if logs_path == minigames:
            self.logs_combo.setCurrentText("Minigames")
        elif logs_path == staff:
            self.logs_combo.setCurrentText("Staff Minigames")
        elif logs_path:
            self.logs_combo.setCurrentText("Свой путь")
            self.custom_logs_input.setText(logs_path)
        else:
            self.logs_combo.setCurrentText("Minigames")
        self._on_logs_type_changed(self.logs_combo.currentText())
        self.platform_combo.setCurrentText("ВКонтакте" if settings.platform == "vk" else "Telegram")
        self._on_platform_changed(self.platform_combo.currentText())
        self.bot_id_input.setText(settings.bot_id or "")
        self.chat_id_input.setText(settings.chat_id or "")
        self.vk_id_input.setText(settings.vk_user_id or "")
        self.delay_slider.setValue(int(float(settings.screenshot_delay or 0.7) * 10))
        self.sound_capture.setChecked(bool(settings.sound_capture))
        self.sound_success.setChecked(bool(settings.sound_success))
        self.sound_error.setChecked(bool(settings.sound_error))
        theme = settings.theme if settings.theme in AVAILABLE_THEMES else "Dark Orange"
        self.theme_combo.setCurrentText(theme)
        self.log_mode_combo.setCurrentText("Только чат" if settings.log_display_mode == "chat" else "Все логи")
        self.error_label.setVisible(False)
        self.nav.set_index(self.nav.index)
        self.apply_theme()
        self.show_current_bind()

    def show_current_bind(self):
        name = "Не задан"
        if self.main_window.current_bind_keycode is not None:
            name = self.main_window._get_key_name(self.main_window.current_bind_keycode)
        self.bind_value.setText(name)
        self.bind_hint.setText("Текущая клавиша для ручного скриншота")
        self.bind_btn.setEnabled(True)
        self.bind_btn.setText("Изменить бинд скриншота")

    def show_bind_waiting(self):
        self.bind_value.setText("...")
        self.bind_hint.setText("Нажмите клавишу для изменения бинда")
        self.bind_btn.setEnabled(False)
        self.bind_btn.setText("Ожидание клавиши")

    def cancel(self):
        self.reload()
        self.main_window.show_main_page()

    def _collect(self):
        logs_path = resolve_logs_path(self.logs_combo.currentText(), self.custom_logs_input.text())
        platform = "vk" if self.platform_combo.currentText() == "ВКонтакте" else "telegram"
        return {
            "nick": self.nick_input.text().strip(),
            "logs": logs_path,
            "platform": platform,
            "bot_id": self.bot_id_input.text().strip(),
            "chat_id": self.chat_id_input.text().strip(),
            "vk_user_id": self.vk_id_input.text().strip(),
            "screenshot_delay": self.delay_slider.value() / 10.0,
            "sound_capture": self.sound_capture.isChecked(),
            "sound_success": self.sound_success.isChecked(),
            "sound_error": self.sound_error.isChecked(),
            "theme": self.theme_combo.currentText(),
            "log_display_mode": "chat" if self.log_mode_combo.currentText() == "Только чат" else "all",
        }

    def _validate_recipient(self, data):
        errors = []
        if data["platform"] == "telegram":
            if ":" not in data["bot_id"]:
                errors.append("Token Bot должен быть в формате число:строка")
            if not data["chat_id"].isdigit():
                errors.append("TG ID должен быть числом")
        elif not data["vk_user_id"].isdigit():
            errors.append("VK ID должен быть числом")
        return errors

    def _validate(self, data):
        errors = []
        if not data["nick"]:
            errors.append("Никнейм не может быть пустым")
        if not data["logs"] or not os.path.exists(data["logs"]):
            errors.append("Путь к логам не существует")
        errors.extend(self._validate_recipient(data))
        return errors

    def save(self):
        data = self._collect()
        errors = self._validate(data)
        if errors:
            self.error_label.setText("\n".join(errors))
            self.error_label.setVisible(True)
            return
        current = load_settings()
        if data["platform"] == "telegram" and (
            data["bot_id"] != (current.bot_id or "") or data["chat_id"] != (current.chat_id or "")
        ):
            try:
                import telebot
                telebot.TeleBot(data["bot_id"]).send_message(
                    int(data["chat_id"]),
                    "✅ HelperTool успешно подключен! Настройки корректны.",
                )
                update_settings(verified_bot_id=data["bot_id"], verified_chat_id=data["chat_id"])
            except Exception:
                self.error_label.setText("Не удалось проверить Telegram-бота и чат")
                self.error_label.setVisible(True)
                return

        current.nick = data["nick"]
        current.logs = data["logs"]
        current.platform = data["platform"]
        current.bot_id = data["bot_id"] or current.bot_id
        current.chat_id = data["chat_id"] or current.chat_id
        current.vk_user_id = data["vk_user_id"] or current.vk_user_id
        current.screenshot_delay = data["screenshot_delay"]
        current.sound_capture = data["sound_capture"]
        current.sound_success = data["sound_success"]
        current.sound_error = data["sound_error"]
        current.use_sound = data["sound_capture"] or data["sound_success"] or data["sound_error"]
        current.theme = data["theme"]
        current.log_display_mode = data["log_display_mode"]
        save_settings(current)
        self.main_window.apply_saved_settings()
        self.main_window.show_main_page()

    def _send_test(self):
        now = time.monotonic()
        wait = TEST_COOLDOWN_SEC - (now - self._last_test_at)
        if self._last_test_at and wait > 0:
            self.error_label.setText(f"Повторная тестовая отправка будет доступна через {int(wait) + 1} сек.")
            self.error_label.setVisible(True)
            return
        data = self._collect()
        errors = []
        if not data["nick"]:
            errors.append("Введите ник")
        errors.extend(self._validate_recipient(data))
        if errors:
            self.error_label.setText("\n".join(errors))
            self.error_label.setVisible(True)
            return
        self._last_test_at = now
        self.test_btn.setEnabled(False)
        self._test_thread = _TestSendThread(data["platform"], data["bot_id"], data["chat_id"], data["vk_user_id"])
        self._test_thread.finished_signal.connect(self._on_test_finished)
        self._test_thread.start()

    def _on_test_finished(self, ok, message):
        self.test_btn.setEnabled(True)
        self.main_window.log_message(message)
        if not ok:
            self.error_label.setText(message.replace("[ERROR] ", ""))
            self.error_label.setVisible(True)
        else:
            self.error_label.setVisible(False)
