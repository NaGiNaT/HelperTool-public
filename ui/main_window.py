import os
import re
import sys
import subprocess
import datetime
from PyQt5.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QTextEdit, QSizePolicy, QStackedWidget, QApplication
)
from PyQt5.QtGui import QColor, QPainter, QPainterPath, QPen
from PyQt5.QtCore import Qt, QTimer, pyqtSignal, QRectF, QEvent

from ui.base_window import BaseWindow
from ui.title_bar import TitleBar
from ui.settings_panel import SettingsPanel, settings_ready
from ui.queue_panel import QueuePanel
from ui.panel_widgets import OnlineBadge, StatCard, ThemedToolTip, UpdateButton
from ui.theme_manager import (
    THEMES, accent_button_style, log_output_style,
    main_window_stylesheet, toolbar_button_style,
)
from core.helpers import gui_print, play_sound
from core.settings import load_settings, update_settings
from core.globals import (
    gui_messages_buffer, platform, vk_user_id,
    previous_sender
)
from config import VERSION
from domain.parser import parse_moderation_line
from services.operation_queue import OperationQueue

from threads.log_monitor import LogMonitorThread
from threads.action_threads import ScreenshotThread
from threads.update_downloader import UpdateDownloaderThread
from updater import check_for_update


class MainWindow(BaseWindow):
    """Главное окно: панель управления и настройки внутри одного окна."""

    sound_requested = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("HelperTool")
        self.setMinimumSize(800, 560)
        self.resize(900, 640)

        self.themes = THEMES

        self.current_theme = self._load_theme()
        self.setStyleSheet(self._get_theme_stylesheet())
        self.setting_bind_mode = False
        self._tooltip = ThemedToolTip()
        self._tooltip_owner = None
        QApplication.instance().installEventFilter(self)

        self.ops = OperationQueue(self, processing_delay=1.5)
        self.ops.log_signal.connect(self.log_message)
        self.ops.sound_signal.connect(self._play_sound)
        self.ops.stats_signal.connect(lambda _t: self.update_stats())
        self.ops.warning_signal.connect(self.log_message)
        self.ops.queue_changed.connect(self._refresh_status_bar)

        self.session_start_time = datetime.datetime.now()
        self.session_timer = QTimer()
        self.session_timer.timeout.connect(self._update_session_timer)
        self.session_timer.start(1000)

        import core.globals as g
        self.filter_new_messages = (g.log_display_mode == 'chat')

        self.current_bind_keycode = None
        self.setting_bind_mode = False
        self.keyboard_listener = None
        self._screenshot_busy = False
        self._screenshot_pending = False
        self._hotkey_held = False
        self._hotkey_shot_armed = True

        self._init_ui()
        self._flush_message_buffer()

        self.sound_requested.connect(self._play_sound)

        self._load_bind()
        self._apply_theme(self.current_theme, announce=False)
        self._load_platform()
        self._check_update_and_show_button()
        self._queue_restored = False

        import core.globals as g
        self.logs_path = g.put_do_logov
        self.log_monitor = LogMonitorThread(self.logs_path)
        self.log_monitor.update_signal.connect(self.log_message)
        self.log_monitor.log_line_signal.connect(self.process_log_line)

    def _load_theme(self):
        t = load_settings().theme
        if t in self.themes:
            return t
        return "Dark Orange"

    def _save_theme(self, tn):
        try:
            update_settings(theme=tn)
        except Exception as e:
            gui_print(f"[ERROR] Ошибка сохранения темы: {e}")

    def _get_theme_stylesheet(self):
        return main_window_stylesheet(self.current_theme)

    def show_widget_tooltip(self, widget):
        text = widget.toolTip() if widget is not None else ""
        if not text:
            self.hide_widget_tooltip()
            return
        self._tooltip_owner = widget
        pos = widget.mapToGlobal(widget.rect().bottomLeft())
        self._tooltip.show_for(text, pos, self.themes[self.current_theme])

    def hide_widget_tooltip(self):
        self._tooltip_owner = None
        if hasattr(self, "_tooltip"):
            self._tooltip.hide()

    def eventFilter(self, obj, event):
        if event.type() == QEvent.ToolTip and isinstance(obj, QWidget):
            text = obj.toolTip()
            if text:
                self._tooltip_owner = obj
                self._tooltip.show_for(text, event.globalPos(), self.themes[self.current_theme])
            else:
                self._tooltip_owner = None
                self._tooltip.hide()
            return True
        if event.type() == QEvent.Leave and obj is getattr(self, "_tooltip_owner", None):
            self._tooltip_owner = None
            self._tooltip.hide()
        elif event.type() in (QEvent.MouseButtonPress, QEvent.Wheel, QEvent.Hide):
            if hasattr(self, "_tooltip"):
                self._tooltip_owner = None
                self._tooltip.hide()
        if getattr(self, "setting_bind_mode", False) and event.type() == QEvent.KeyPress:
            self.keyPressEvent(event)
            return True
        return super().eventFilter(obj, event)

    def _apply_theme(self, tn, announce=True):
        if tn not in self.themes:
            return
        self.current_theme = tn
        self.setStyleSheet(self._get_theme_stylesheet())
        if hasattr(self, "_tooltip"):
            self._tooltip.hide()
        self._update_theme_specific_styles()
        self._update_log_mode_btn_style()
        self._recolor_existing_messages()
        self._save_theme(tn)
        if announce:
            gui_print(f"[SYSTEM] Тема изменена на: {tn}")
        if hasattr(self, "settings_btn"):
            self._refresh_settings_button()

    def _update_theme_specific_styles(self):
        if hasattr(self, 'title_bar'):
            self.title_bar.apply_theme(self.current_theme)
        toolbar = toolbar_button_style(self.current_theme)
        self.log_mode_btn.setStyleSheet(
            f"color: {self.themes[self.current_theme]['text_secondary']}; background: transparent; font-size: 12px;"
        )
        self.settings_btn.setStyleSheet(toolbar)
        self.queue_btn.setStyleSheet(toolbar)
        self.clear_btn.setStyleSheet(toolbar)
        theme = self.themes[self.current_theme]
        self.update_btn.apply_theme(theme)
        self.mute_card.flash_color = theme["mute"]
        self.warn_card.flash_color = theme["warn"]
        self.kick_card.flash_color = theme["kick"]
        for card in (self.mute_card, self.warn_card, self.kick_card):
            card.apply_theme(theme)
        for label in (self.monitor_label, self.platform_label, self.bind_label, self.session_timer_label):
            label.setStyleSheet(f"color: {theme['text_secondary']}; background: transparent; font-size: 12px;")
        self.log_output.setStyleSheet(log_output_style(self.current_theme))
        self.settings_panel.apply_theme()
        self.online_badge.apply_theme(theme)
        self.update()

    def _load_platform(self):
        global platform, vk_user_id
        try:
            settings = load_settings()
            platform = settings.platform or 'telegram'
            vk_user_id = settings.vk_user_id or ''
        except Exception as e:
            gui_print(f"[ERROR] Ошибка загрузки платформы: {e}")

    def _check_update_and_show_button(self):
        has_update, new_version, download_url = check_for_update()
        if has_update and download_url:
            self.update_btn.setVisible(True)
            self.update_btn.setEnabled(True)
            self.update_btn.setText("Обновить")
            self.update_btn.setToolTip(f"Доступна версия {new_version}. Нажмите, чтобы скачать и установить.")
            self.update_btn.start_attention()
            self._update_download_url = download_url
            self._update_version = new_version
            gui_print(f"[SYSTEM] Доступна новая версия: {new_version}")
        else:
            self.update_btn.stop_attention()
            self.update_btn.setVisible(False)

    def _start_update_download(self):
        if not hasattr(self, '_update_download_url') or not self._update_download_url:
            gui_print("[ERROR] Ссылка для скачивания не найдена")
            return
        self.update_btn.stop_attention()
        self.update_btn.setEnabled(False)
        self.update_btn.setText("Скачивание...")
        self.download_thread = UpdateDownloaderThread(self._update_download_url)
        self.download_thread.progress.connect(self._on_update_progress)
        self.download_thread.finished.connect(self._on_update_downloaded)
        self.download_thread.start()

    def _on_update_progress(self, percent):
        self.update_btn.setText(f"Загрузка {percent}%")

    def _on_update_downloaded(self, success, filepath_or_error):
        if success:
            gui_print(f"[SYSTEM] Обновление скачано")
            self._restart_with_update(filepath_or_error)
        else:
            gui_print(f"[ERROR] Ошибка скачивания обновления: {filepath_or_error}")
            self.update_btn.setEnabled(True)
            self.update_btn.setText("Обновить")
            self.update_btn.start_attention()

    def _restart_with_update(self, new_exe_path):
        if not getattr(sys, 'frozen', False):
            gui_print("[WARNING] Автообновление работает только в .exe")
            gui_print(f"[INFO] Новый файл скачан: {new_exe_path}")
            self.update_btn.setEnabled(True)
            self.update_btn.setText("Обновить")
            self.update_btn.start_attention()
            return

        current_exe = sys.executable
        current_dir = os.path.dirname(current_exe)
        final_exe = os.path.join(current_dir, 'HelperTool.exe')

        bat_path = os.path.join(os.environ.get('TEMP', current_dir), 'helpertool_update.bat')

        with open(bat_path, 'w', encoding='utf-8') as f:
            f.write(f'''@echo off
chcp 65001 >nul
echo Обновление HelperTool...
echo Закрытие старой версии...
taskkill /f /im HelperTool.exe >nul 2>&1
timeout /t 3 /nobreak >nul
echo Установка обновления...
:retry
move /Y "{new_exe_path}" "{final_exe}"
if exist "{new_exe_path}" (
    echo Файл занят, повтор...
    timeout /t 2 /nobreak >nul
    goto retry
)
echo Запуск...
explorer.exe "{final_exe}"
del "%~f0"
''')

        subprocess.Popen(
            ['cmd', '/c', bat_path],
            shell=True,
            creationflags=subprocess.CREATE_NEW_CONSOLE if sys.platform == 'win32' else 0
        )

        os._exit(0)

    def _init_ui(self):
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(2, 2, 2, 2)
        main_layout.setSpacing(0)
        content_widget = QWidget()
        content_layout = QVBoxLayout(content_widget)
        content_layout.setContentsMargins(10, 10, 10, 10)

        self.title_bar = TitleBar(f"HelperTool  {VERSION}", self)
        self.title_label = self.title_bar.title_label

        self.update_btn = UpdateButton(self)
        self.update_btn.setToolTip("Скачать и установить новую версию")
        self.update_btn.setVisible(False)
        self.update_btn.clicked.connect(self._start_update_download)
        self.title_bar.add_widget(self.update_btn)
        self.online_badge = OnlineBadge()
        self.title_bar.add_widget(self.online_badge)

        self.minimize_btn = self.title_bar.minimize_btn
        self.maximize_btn = self.title_bar.maximize_btn
        self.close_btn = self.title_bar.close_btn
        main_layout.addWidget(self.title_bar)

        stats_layout = QHBoxLayout()
        stats_layout.setSpacing(10)
        theme = self.themes[self.current_theme]
        self.mute_card = StatCard("Муты", theme["mute"])
        self.warn_card = StatCard("Предупреждения", theme["warn"])
        self.kick_card = StatCard("Кики", theme["kick"])
        self.mutes_label = self.mute_card.value_label
        self.warns_label = self.warn_card.value_label
        self.kicks_label = self.kick_card.value_label
        for card in (self.mute_card, self.warn_card, self.kick_card):
            stats_layout.addWidget(card, 1)
        content_layout.addLayout(stats_layout)

        journal_bar = QHBoxLayout()
        self.log_mode_btn = QLabel()
        self.log_mode_btn.setToolTip("Текущий режим журнала. Меняется в настройках.")
        self.clear_btn = QPushButton("Очистить")
        self.clear_btn.setToolTip("Очистить журнал")
        self.clear_btn.clicked.connect(self._clear_logs)
        journal_bar.addWidget(self.log_mode_btn)
        journal_bar.addStretch()
        journal_bar.addWidget(self.clear_btn)
        content_layout.addLayout(journal_bar)

        self.log_output = QTextEdit()
        self.log_output.setReadOnly(True)
        self.log_output.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        content_layout.addWidget(self.log_output, 1)

        bottom = QHBoxLayout()
        self.monitor_label = QLabel("Мониторинг")
        self.platform_label = QLabel("Платформа")
        self.bind_label = QLabel("Бинд: не задан")
        self.session_timer_label = QLabel("Сессия: 00:00")
        for label in (self.monitor_label, self.platform_label, self.bind_label, self.session_timer_label):
            bottom.addWidget(label)
        bottom.addStretch()
        self.queue_btn = QPushButton("Очередь")
        self.queue_btn.setToolTip("Открыть очередь отправки")
        self.queue_btn.clicked.connect(self.show_queue)
        self.settings_btn = QPushButton("Настройки")
        self.settings_btn.setToolTip("Открыть настройки")
        self.settings_btn.clicked.connect(self.show_settings)
        bottom.addWidget(self.queue_btn)
        bottom.addWidget(self.settings_btn)
        content_layout.addLayout(bottom)

        self.bind_btn = QPushButton("Изменить бинд")
        self.bind_btn.clicked.connect(self._start_binding)
        self.bind_btn.hide()

        self.settings_panel = SettingsPanel(self)
        self.queue_panel = QueuePanel(self)
        self.pages = QStackedWidget()
        self.pages.addWidget(content_widget)
        self.pages.addWidget(self.settings_panel)
        self.pages.addWidget(self.queue_panel)
        main_layout.addWidget(self.pages)

        self.allowed_keys = (
            list(range(Qt.Key_A, Qt.Key_Z + 1)) + list(range(Qt.Key_0, Qt.Key_9 + 1)) + list(range(Qt.Key_F1, Qt.Key_F24 + 1)) +
            [Qt.Key_Insert, Qt.Key_Delete, Qt.Key_Home, Qt.Key_End, Qt.Key_PageUp, Qt.Key_PageDown, Qt.Key_Print, Qt.Key_Pause,
             Qt.Key_Escape, Qt.Key_Left, Qt.Key_Right, Qt.Key_Up, Qt.Key_Down, Qt.Key_Shift, Qt.Key_Control, Qt.Key_Alt,
             Qt.Key_Meta, Qt.Key_AltGr, Qt.Key_Space, Qt.Key_Return, Qt.Key_Enter, Qt.Key_Tab, Qt.Key_Backspace,
             Qt.Key_CapsLock, Qt.Key_NumLock, Qt.Key_ScrollLock, Qt.Key_Menu, Qt.Key_Backtab, Qt.Key_QuoteLeft,
             Qt.Key_Backslash, Qt.Key_BracketLeft, Qt.Key_BracketRight, Qt.Key_Semicolon, Qt.Key_Apostrophe, Qt.Key_Comma,
             Qt.Key_Period, Qt.Key_Slash, Qt.Key_Equal, Qt.Key_Minus, Qt.Key_AsciiTilde, Qt.Key_Exclam, Qt.Key_At,
             Qt.Key_NumberSign, Qt.Key_Dollar, Qt.Key_Percent, Qt.Key_Ampersand, Qt.Key_Asterisk, Qt.Key_Plus, Qt.Key_Less,
             Qt.Key_Greater, Qt.Key_Underscore, Qt.Key_Question, Qt.Key_ParenLeft, Qt.Key_ParenRight]
        )
        self._update_log_mode_btn_style()

    def setup_initial_display(self):
        import core.globals as g
        self.filter_new_messages = (g.log_display_mode == 'chat')
        self._update_log_mode_btn_style()

    def start_session(self):
        import core.globals as g
        g.main_window = self
        self.setup_initial_display()
        self._flush_message_buffer()
        if not self._queue_restored:
            self.ops.restore()
            self._queue_restored = True
        self._sync_monitor()
        self.update_stats()
        self._refresh_settings_button()
        if not settings_ready():
            self.log_message("[WARNING] HelperTool не настроен. Откройте настройки.")
        self._start_presence()

    def _start_presence(self):
        self.presence_timer = QTimer(self)
        self.presence_timer.timeout.connect(self._refresh_presence)
        self.presence_timer.start(60_000)
        self._refresh_presence()

    def _refresh_presence(self):
        from domain.presence import configured, ping_and_stats

        if not configured():
            self.online_badge.set_unavailable()
            return
        try:
            stats = ping_and_stats()
        except Exception:
            self.online_badge.set_unavailable()
            return
        if not stats:
            self.online_badge.set_unavailable()
            return
        online, total = stats
        self.online_badge.set_counts(online, total)

    def show_settings(self):
        self.settings_panel.reload()
        self.pages.setCurrentWidget(self.settings_panel)

    def show_main_page(self):
        self.pages.setCurrentIndex(0)

    def apply_saved_settings(self):
        from core.globals import reload_globals_from_config
        import core.globals as g

        reload_globals_from_config()
        self._load_platform()
        self._load_bind()
        self._apply_theme(load_settings().theme, announce=False)
        self.filter_new_messages = (g.log_display_mode == 'chat')
        self._update_log_mode_btn_style()
        self.settings_panel.apply_theme()
        self._sync_monitor()
        self._refresh_settings_button()
        self._refresh_status_bar()
        self.log_message("[SYSTEM] Настройки сохранены.")

    def _sync_monitor(self):
        import core.globals as g

        path = g.put_do_logov or ""
        if self.log_monitor is not None and self.log_monitor.logs_path == path and self.log_monitor.isRunning():
            return
        if self.log_monitor is not None:
            self.log_monitor.stop()
        self.logs_path = path
        self.log_monitor = LogMonitorThread(path)
        self.log_monitor.update_signal.connect(self.log_message)
        self.log_monitor.log_line_signal.connect(self.process_log_line)
        if path and os.path.exists(path) and settings_ready():
            self.log_monitor.start()

    def _refresh_settings_button(self):
        if settings_ready():
            self.settings_btn.setStyleSheet(toolbar_button_style(self.current_theme))
        else:
            self.settings_btn.setStyleSheet(accent_button_style(self.current_theme))

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        theme = self.themes[self.current_theme]
        frame = QRectF(self.rect().adjusted(1, 1, -1, -1))
        clip = QPainterPath()
        clip.addRoundedRect(frame, 8, 8)
        painter.setClipPath(clip)
        painter.fillRect(frame, QColor(theme["background"]))
        painter.fillRect(QRectF(frame.x(), frame.y(), frame.width(), 35), QColor(theme["secondary"]))
        painter.setClipping(False)
        painter.setPen(QPen(QColor(theme["secondary_hover"]), 2))
        painter.setBrush(Qt.NoBrush)
        painter.drawRoundedRect(frame, 8, 8)

    def closeEvent(self, event):
        self.shutdown()
        super().closeEvent(event)

    def _flush_message_buffer(self):
        global gui_messages_buffer
        for m in gui_messages_buffer:
            self.log_message(m)
        gui_messages_buffer.clear()

    def update_stats(self):
        import core.globals as g
        self.mute_card.set_value(g.all_mutes)
        self.warn_card.set_value(g.all_warns)
        self.kick_card.set_value(g.all_kicks)
        self._refresh_status_bar()

    def _refresh_status_bar(self):
        import core.globals as g
        running = self.log_monitor.isRunning() if getattr(self, "log_monitor", None) is not None else False
        self.monitor_label.setText("Мониторинг включён" if running else "Мониторинг выключен")
        self.platform_label.setText("ВКонтакте" if g.platform == "vk" else "Telegram")
        active = len([job for job in self.ops.jobs_snapshot() if job.status in ("queued", "captured", "sending", "retry")])
        self.queue_btn.setText(f"Очередь: {active}")

    def show_queue(self):
        self.queue_panel.refresh()
        self.pages.setCurrentWidget(self.queue_panel)

    def _update_session_timer(self):
        elapsed = datetime.datetime.now() - self.session_start_time
        ts = int(elapsed.total_seconds())
        d, h = ts // 86400, (ts % 86400) // 3600
        m, s = (ts % 3600) // 60, ts % 60
        if d > 0:
            self.session_timer_label.setText(f"Сессия: {d:02d}:{h:02d}:{m:02d}:{s:02d}")
        elif h > 0:
            self.session_timer_label.setText(f"Сессия: {h:02d}:{m:02d}:{s:02d}")
        else:
            self.session_timer_label.setText(f"Сессия: {m:02d}:{s:02d}")

    def _clear_logs(self):
        self.log_output.clear()

    def _update_log_mode_btn_style(self):
        import core.globals as g
        if hasattr(self, 'log_mode_btn'):
            chat_only = g.log_display_mode == 'chat'
            self.filter_new_messages = chat_only
            self.log_mode_btn.setText("Журнал: только чат" if chat_only else "Журнал: все логи")

    def _save_log_display_mode(self):
        import core.globals as g
        try:
            update_settings(log_display_mode=g.log_display_mode)
        except Exception as e:
            gui_print(f"[ERROR] Ошибка сохранения режима отображения: {e}")

    def _is_chat_display_line(self, message):
        if "[CHAT]" in message:
            return True
        return bool(self.filter_new_messages and re.match(r"^\d{2}:\d{2}:\d{2}\s", message))

    def _format_chat_log_line(self, message):
        match = re.match(
            r"^\[(\d{2}:\d{2}:\d{2})\]\s+\[[^\]]+\]\s+\[[^\]]+\]\s+(.*)$",
            message,
        )
        if not match:
            return message
        return f"{match.group(1)} {match.group(2)}"

    def _colored_log_line(self, message, theme, chat_shadow=False):
        is_chat = self._is_chat_display_line(message)
        if "[ERROR]" in message:
            color = theme["error"]
        elif "[WARNING]" in message:
            color = theme["warning"]
        elif "[SUCCESS]" in message:
            color = theme["success"]
        elif "[SYSTEM]" in message:
            color = theme["accent"]
        elif is_chat:
            color = theme["chat"]
        else:
            color = theme["text"]
        shadow = ""
        if chat_shadow and is_chat and "[ERROR]" not in message and "[WARNING]" not in message and "[SUCCESS]" not in message and "[SYSTEM]" not in message:
            shadow = " text-shadow: 0 0 2px rgba(255,255,255,0.3);"
        weight = "bold" if is_chat or any(tag in message for tag in ("[ERROR]", "[WARNING]", "[SUCCESS]", "[SYSTEM]")) else "normal"
        return f'<span style="color: {color}; font-weight: {weight};{shadow}">{message}</span>'

    def log_message(self, message):
        if not isinstance(message, str):
            message = str(message)
        if self.filter_new_messages:
            if not any(t in message for t in ['[SYSTEM]', '[SUCCESS]', '[ERROR]', '[WARNING]', '[CHAT]']):
                if '[CHAT]' not in message:
                    return
        if self.filter_new_messages and "[CHAT]" in message:
            message = self._format_chat_log_line(message)
        t = self.themes[self.current_theme]
        if self.current_theme == "Light White":
            cm = self._colored_log_line(message, t, chat_shadow=False)
        else:
            cm = self._colored_log_line(message, t, chat_shadow=True)
        sb = self.log_output.verticalScrollBar()
        was_bottom = sb.value() == sb.maximum()
        self.log_output.append(cm)
        if was_bottom:
            sb.setValue(sb.maximum())

    def _recolor_existing_messages(self):
        if not self.log_output.toPlainText():
            return
        sb = self.log_output.verticalScrollBar()
        cp = sb.value()
        at_bottom = sb.value() == sb.maximum()
        pt = self.log_output.toPlainText()
        self.log_output.clear()
        t = self.themes[self.current_theme]
        for line in pt.split('\n'):
            if not line.strip():
                continue
            cm = self._colored_log_line(line, t, chat_shadow=self.current_theme != "Light White")
            self.log_output.append(cm)
        if at_bottom:
            sb.setValue(sb.maximum())
        else:
            sb.setValue(cp)

    def process_log_line(self, line):
        global previous_sender
        import core.globals as g
        if previous_sender == line:
            return
        if not self.filter_new_messages or '[CHAT]' in line:
            self.log_message(line)
        try:
            event = parse_moderation_line(line, g.my_nickname)
            if event is None:
                return
            previous_sender = line
            self.ops.enqueue(event)
        except Exception as e:
            self.log_message(f"[ERROR] Ошибка при обработке строки '{line}': {e}")

    def take_screenshot(self, e=None):
        # CaptureThread presses 't' for mute/warn — ignore hotkey during op.
        if getattr(self, 'ops', None) is not None and self.ops.is_busy:
            return
        if self._screenshot_busy or (
            hasattr(self, 'screenshot_thread') and self.screenshot_thread is not None
            and self.screenshot_thread.isRunning()
        ):
            self._screenshot_pending = True
            return

        self._screenshot_busy = True
        self.log_message("[SYSTEM] Создание скриншота...")
        self.screenshot_thread = ScreenshotThread()
        self.screenshot_thread.finished_signal.connect(
            self._on_screenshot_created, Qt.UniqueConnection
        )
        self.screenshot_thread.start()

    def _on_screenshot_created(self, success, message, filename):
        global platform
        if message:
            self.log_message(message)
        if success and filename:
            self._load_platform()
            self.ops.enqueue_screenshot(filename, platform)
            play_sound("capture")
        elif not success:
            play_sound("error")
        self._release_screenshot()

    def _release_screenshot(self):
        self._screenshot_busy = False
        if self._screenshot_pending:
            self._screenshot_pending = False
            QTimer.singleShot(0, self.take_screenshot)

    def _start_binding(self):
        if not self.setting_bind_mode:
            self.setting_bind_mode = True
            self.bind_btn.setText("Нажмите клавишу...")
            self.bind_btn.setEnabled(False)
            if hasattr(self, "settings_panel"):
                self.settings_panel.show_bind_waiting()
            self.grabKeyboard()
            self.setFocus(Qt.OtherFocusReason)

    def keyPressEvent(self, event):
        if self.setting_bind_mode:
            key = event.key()
            if key in [Qt.Key_Shift, Qt.Key_Control, Qt.Key_Alt, Qt.Key_Meta, Qt.Key_CapsLock, Qt.Key_NumLock, Qt.Key_ScrollLock]:
                event.accept()
                return
            if key in self.allowed_keys:
                self.current_bind_keycode = key
                key_name = self._get_key_name(key)
                try:
                    update_settings(bind_keycode=int(key))
                except Exception as e:
                    gui_print(f"[ERROR] Ошибка сохранения бинда: {e}")
                self.bind_label.setText(f"Бинд: {key_name}")
                gui_print(f"[SYSTEM] Бинд установлен: {key_name}")
            self.setting_bind_mode = False
            self.bind_btn.setText("Изменить бинд скриншота")
            self.bind_btn.setEnabled(True)
            if hasattr(self, "settings_panel"):
                self.settings_panel.show_current_bind()
            self.releaseKeyboard()
            self._setup_global_shortcut()
            event.accept()
        else:
            super().keyPressEvent(event)

    def _load_bind(self):
        try:
            saved_key = load_settings().bind_keycode
            if saved_key is None:
                self.bind_label.setText("Бинд: не задан")
                if hasattr(self, "settings_panel"):
                    self.settings_panel.show_current_bind()
                return
            self.current_bind_keycode = int(saved_key)
            self.bind_label.setText(f"Бинд: {self._get_key_name(self.current_bind_keycode)}")
            if hasattr(self, "settings_panel"):
                self.settings_panel.show_current_bind()
            self._setup_global_shortcut()
        except Exception as e:
            self.bind_label.setText("Текущий бинд: Ошибка загрузки")
            gui_print(f"[ERROR] Ошибка загрузки бинда: {e}")

    def _setup_global_shortcut(self):
        import pynput.keyboard as pynput_kb
        try:
            if self.keyboard_listener is not None:
                try:
                    self.keyboard_listener.stop()
                except Exception:
                    pass
                self.keyboard_listener = None

            self._hotkey_held = False
            self._hotkey_shot_armed = True

            if self.current_bind_keycode is None:
                return

            pynput_key = self._qt_key_to_pynput(self.current_bind_keycode)
            if not pynput_key:
                return

            def _keys_match(key) -> bool:
                try:
                    if key == pynput_key:
                        return True
                    # Windows may emit both KeyCode(char=...) and vk variants.
                    if hasattr(key, 'vk') and hasattr(pynput_key, 'vk'):
                        if key.vk is not None and key.vk == pynput_key.vk:
                            return True
                    if hasattr(key, 'char') and hasattr(pynput_key, 'char'):
                        if key.char and pynput_key.char and key.char.lower() == pynput_key.char.lower():
                            return True
                except Exception:
                    return False
                return False

            def on_press(key):
                try:
                    if not _keys_match(key):
                        return
                    # Key-repeat while held must not queue more screenshots.
                    if self._hotkey_held or not self._hotkey_shot_armed:
                        return
                    self._hotkey_held = True
                    self._hotkey_shot_armed = False
                    QTimer.singleShot(0, self.take_screenshot)
                except Exception:
                    pass

            def on_release(key):
                try:
                    if _keys_match(key):
                        self._hotkey_held = False
                        self._hotkey_shot_armed = True
                except Exception:
                    pass

            self.keyboard_listener = pynput_kb.Listener(
                on_press=on_press,
                on_release=on_release,
                suppress=False,
            )
            self.keyboard_listener.start()
        except Exception as e:
            gui_print(f"[ERROR] Ошибка настройки горячей клавиши: {e}")

    def _qt_key_to_pynput(self, qt_key_code):
        import pynput.keyboard as pynput_kb
        from pynput.keyboard import Key
        if Qt.Key_A <= qt_key_code <= Qt.Key_Z:
            return pynput_kb.KeyCode.from_char(chr(qt_key_code).lower())
        if Qt.Key_0 <= qt_key_code <= Qt.Key_9:
            return pynput_kb.KeyCode.from_char(chr(qt_key_code))
        if Qt.Key_F1 <= qt_key_code <= Qt.Key_F24:
            return getattr(Key, f'f{qt_key_code - Qt.Key_F1 + 1}')
        mapping = {
            Qt.Key_Insert: Key.insert, Qt.Key_Delete: Key.delete,
            Qt.Key_Home: Key.home, Qt.Key_End: Key.end,
            Qt.Key_PageUp: Key.page_up, Qt.Key_PageDown: Key.page_down,
            Qt.Key_Print: Key.print_screen, Qt.Key_Pause: Key.pause,
            Qt.Key_Escape: Key.esc, Qt.Key_Left: Key.left,
            Qt.Key_Right: Key.right, Qt.Key_Up: Key.up, Qt.Key_Down: Key.down,
            Qt.Key_Shift: Key.shift, Qt.Key_Control: Key.ctrl,
            Qt.Key_Alt: Key.alt, Qt.Key_Space: Key.space,
            Qt.Key_Return: Key.enter, Qt.Key_Enter: Key.enter,
            Qt.Key_Tab: Key.tab, Qt.Key_Backspace: Key.backspace,
            Qt.Key_CapsLock: Key.caps_lock, Qt.Key_NumLock: Key.num_lock,
        }
        if qt_key_code in mapping:
            return mapping[qt_key_code]
        return None

    def _get_key_name(self, key_code):
        if key_code is None:
            return "Не задан"
        if Qt.Key_A <= key_code <= Qt.Key_Z:
            return chr(key_code)
        if Qt.Key_0 <= key_code <= Qt.Key_9:
            return chr(key_code)
        if Qt.Key_F1 <= key_code <= Qt.Key_F24:
            return f"F{key_code - Qt.Key_F1 + 1}"
        names = {
            Qt.Key_Insert: "Insert", Qt.Key_Delete: "Delete",
            Qt.Key_Home: "Home", Qt.Key_End: "End",
            Qt.Key_PageUp: "Page Up", Qt.Key_PageDown: "Page Down",
            Qt.Key_Print: "Print Screen", Qt.Key_Pause: "Pause",
            Qt.Key_Escape: "Esc", Qt.Key_Left: "←", Qt.Key_Right: "→",
            Qt.Key_Up: "↑", Qt.Key_Down: "↓", Qt.Key_Shift: "Shift",
            Qt.Key_Control: "Ctrl", Qt.Key_Alt: "Alt",
            Qt.Key_Space: "Space", Qt.Key_Return: "Enter",
            Qt.Key_Enter: "Enter", Qt.Key_Tab: "Tab",
            Qt.Key_Backspace: "Backspace", Qt.Key_CapsLock: "Caps Lock",
        }
        return names.get(key_code, f"Key_{key_code}")

    def _play_sound(self, kind="capture"):
        play_sound(kind)

    def shutdown(self):
        try:
            if hasattr(self, "_tooltip"):
                self._tooltip.hide()
            app = QApplication.instance()
            if app is not None:
                app.removeEventFilter(self)
            if hasattr(self, 'session_timer'):
                self.session_timer.stop()
            if hasattr(self, 'presence_timer'):
                self.presence_timer.stop()
            if hasattr(self, 'log_monitor'):
                self.log_monitor.stop()
            if hasattr(self, 'ops'):
                self.ops.stop()
            for attr in ['screenshot_thread', 'download_thread']:
                if hasattr(self, attr) and getattr(self, attr) is not None:
                    getattr(self, attr).quit()
            if hasattr(self, 'keyboard_listener') and self.keyboard_listener:
                self.keyboard_listener.stop()
        except Exception as e:
            gui_print(f"[ERROR] Ошибка при закрытии: {e}")