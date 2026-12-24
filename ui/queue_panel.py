import os
import time

from PyQt5.QtCore import QTimer
from PyQt5.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QScrollArea,
)

from core.paths import thumbnail_path
from domain.notifier import clean_html
from ui.panel_widgets import QueueCard

FILTERS = (
    ("all", "Все"),
    ("active", "В процессе"),
    ("retry", "Повтор"),
    ("sent", "Отправленные"),
    ("failed", "Ошибки"),
)

KIND_LABELS = {
    "screenshot": "Скриншот",
    "mute": "Мут",
    "warn": "Предупреждение",
    "kick": "Кик",
}

STATUS_LABELS = {
    "queued": "В очереди",
    "captured": "Ожидает отправки",
    "sending": "Отправляется",
    "retry": "Ожидает повтор",
    "sent": "Отправлено",
    "failed": "Ошибка",
    "rejected": "Отклонено",
}


class QueuePanel(QWidget):
    def __init__(self, main_window):
        super().__init__(main_window)
        self.main_window = main_window
        self.filter_name = "all"
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)

        header = QHBoxLayout()
        title = QLabel("Очередь отправки")
        title.setObjectName("queueTitle")
        header.addWidget(title)
        header.addStretch()
        back = QPushButton("Назад")
        back.setToolTip("Вернуться на главную панель")
        back.clicked.connect(main_window.show_main_page)
        header.addWidget(back)
        layout.addLayout(header)

        filters = QHBoxLayout()
        self.filter_buttons = {}
        for key, label in FILTERS:
            button = QPushButton(label)
            button.setToolTip(f"Показать: {label.lower()}")
            button.clicked.connect(lambda _checked=False, name=key: self.set_filter(name))
            filters.addWidget(button)
            self.filter_buttons[key] = button
        filters.addStretch()
        layout.addLayout(filters)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.list_host = QWidget()
        self.list_layout = QVBoxLayout(self.list_host)
        self.list_layout.setContentsMargins(0, 0, 0, 0)
        self.list_layout.setSpacing(8)
        self.list_layout.addStretch()
        self.scroll.setWidget(self.list_host)
        layout.addWidget(self.scroll, 1)

        self.empty_label = QLabel("В этой сессии пока нет отправок.")
        layout.addWidget(self.empty_label)

        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(1000)
        main_window.ops.queue_changed.connect(self.refresh)

    def set_filter(self, name):
        self.filter_name = name
        self.refresh()

    def _matches(self, job):
        if self.filter_name == "active":
            return job.status in ("queued", "captured", "sending", "retry")
        if self.filter_name == "retry":
            return job.status == "retry"
        if self.filter_name == "sent":
            return job.status == "sent"
        if self.filter_name == "failed":
            return job.status == "failed"
        return True

    def refresh(self):
        theme = self.main_window.themes[self.main_window.current_theme]
        while self.list_layout.count() > 1:
            item = self.list_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()

        jobs = [job for job in self.main_window.ops.jobs_snapshot() if self._matches(job)]
        self.empty_label.setVisible(not jobs)
        for job in jobs:
            card = QueueCard()
            card.job_id = job.id
            card.title_label.setText(self._title(job))
            card.meta_label.setText(self._meta(job))
            card.reason_label.setText(self._reason(job))
            card.reason_label.setVisible(bool(card.reason_label.text()))
            card.detail_label.setText(self._detail(job))
            card.apply_theme(theme, status=job.status)
            card.set_thumbnail(self._thumb(job), theme, rejected=job.status == "rejected")
            active = job.status in ("queued", "captured", "sending", "retry")
            card.stop_btn.setVisible(active)
            card.stop_btn.clicked.connect(lambda _checked=False, job_id=job.id: self._reject(job_id))
            self.list_layout.insertWidget(self.list_layout.count() - 1, card)

    def _reject(self, job_id):
        self.main_window.ops.reject_job(job_id)
        self.refresh()

    def _nick(self, job):
        if job.payload is not None:
            return clean_html(job.payload.target_html).split("┃")[0].strip()
        if job.event is not None:
            return clean_html(job.event.target_html).split("┃")[0].strip()
        return ""

    def _title(self, job):
        if job.kind == "screenshot":
            return "Скриншот по запросу"
        nick = self._nick(job)
        return nick or KIND_LABELS.get(job.kind, job.kind)

    def _meta(self, job):
        if job.kind == "screenshot":
            return "Ручной скриншот"
        return KIND_LABELS.get(job.kind, job.kind)

    def _reason(self, job):
        if job.kind not in ("mute", "warn"):
            return ""
        if job.payload is not None and job.payload.reason:
            return f"Причина: {job.payload.reason}"
        if job.event is not None and job.event.reason:
            return f"Причина: {job.event.reason}"
        return ""

    def _thumb(self, job):
        thumb = thumbnail_path(job.id)
        if os.path.exists(thumb):
            return thumb
        if job.photo_path and os.path.exists(job.photo_path):
            return job.photo_path
        return ""

    def _detail(self, job):
        status = STATUS_LABELS.get(job.status, job.status)
        if job.status == "retry" and job.next_retry_at:
            left = max(0, int(job.next_retry_at - time.time()))
            status = f"Повтор через {left} сек."
        platform = "ВКонтакте" if job.platform == "vk" else "Telegram"
        return f"{status} · {platform}"
