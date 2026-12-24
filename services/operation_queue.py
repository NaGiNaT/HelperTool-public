import os
import time as tm

from PyQt5.QtCore import QObject, Qt, QTimer, pyqtSignal

import core.globals as g
from core.paths import screenshot_path, thumbnail_path
from domain.events import ModerationEvent, PunishmentType
from domain.notifier import SendPayload, clean_html
from services.operation_store import load_unfinished, new_job, save_job
from threads.action_threads import CaptureThread, KickPrepareThread
from threads.message_sender import MessageSenderThread


class OperationQueue(QObject):
    log_signal = pyqtSignal(str)
    sound_signal = pyqtSignal(str)
    stats_signal = pyqtSignal(str)
    warning_signal = pyqtSignal(str)
    queue_changed = pyqtSignal()

    def __init__(self, parent=None, processing_delay: float = 1.5):
        super().__init__(parent)
        self.processing_delay = processing_delay
        self.session_started_at = tm.time()
        self._capture_queue = []
        self._send_queue = []
        self._jobs = {}
        self._history = []
        self._busy = False
        self._worker = None
        self._active_job_id = None
        self._active_sender = None
        self._stopped = False
        self._recent_keys = {}
        self._dedupe_sec = 3.0
        self._prepare_handled = False

    @staticmethod
    def _event_key(event: ModerationEvent) -> str:
        return f'{event.event_type.value}|{event.target_html}|{event.reason}|{event.line}'

    @property
    def is_busy(self) -> bool:
        return self._busy

    def session_history(self) -> list:
        return list(self._history)

    @staticmethod
    def _save_thumbnail(job):
        if not job.photo_path or not os.path.exists(job.photo_path):
            return
        try:
            from PIL import Image
            with Image.open(job.photo_path) as image:
                image = image.convert("RGB")
                image.thumbnail((320, 180))
                image.save(thumbnail_path(job.id), "JPEG", quality=80)
        except Exception:
            pass

    def jobs_snapshot(self) -> list:
        jobs = list(self._jobs.values())
        unfinished = [job for job in jobs if job.status in ("queued", "captured", "sending", "retry")]
        finished = [job for job in jobs if job.status not in ("queued", "captured", "sending", "retry")]
        unfinished.sort(key=lambda job: job.created_at, reverse=True)
        finished.sort(key=lambda job: job.finished_at or job.updated_at, reverse=True)
        return unfinished + finished

    def reject_job(self, job_id: str) -> bool:
        job = self._jobs.get(job_id)
        if job is None or job.status in ("sent", "failed", "rejected"):
            return False
        if job_id in self._capture_queue:
            self._capture_queue.remove(job_id)
        if job_id in self._send_queue:
            self._send_queue.remove(job_id)
        if self._active_job_id == job_id:
            job.status = "rejected"
            save_job(job)
            self.log_signal.emit(self._rejected_message(job))
            self.queue_changed.emit()
            return True
        self._finish_job(job, "rejected", self._rejected_message(job))
        self.queue_changed.emit()
        return True

    @staticmethod
    def _rejected_message(job) -> str:
        labels = {
            "screenshot": "скриншота",
            "mute": "мута",
            "warn": "предупреждения",
            "kick": "кика",
        }
        return f"[SYSTEM] Отправка {labels.get(job.kind, 'сообщения')} отклонена."

    def enqueue(self, event: ModerationEvent):
        key = self._event_key(event)
        now = tm.monotonic()
        last = self._recent_keys.get(key)
        if last is not None and now - last < self._dedupe_sec:
            return
        self._recent_keys[key] = now
        self._recent_keys = {
            k: ts for k, ts in self._recent_keys.items() if now - ts < self._dedupe_sec
        }

        job = new_job(
            event.event_type.value,
            g.platform,
            self._destination(g.platform),
            status="queued",
            event=event,
        )
        self._jobs[job.id] = job
        self._capture_queue.append(job.id)
        self.log_signal.emit(self._detected_message(event))
        self.queue_changed.emit()
        if not self._busy:
            self._process_next()

    def enqueue_screenshot(self, filename: str, platform_name: str = ""):
        platform_name = platform_name or g.platform
        job = new_job(
            "screenshot",
            platform_name,
            self._destination(platform_name),
            status="captured",
            photo_path=filename,
        )
        job.vk_random_id = job.vk_state().random_id
        self._save_thumbnail(job)
        save_job(job)
        self._jobs[job.id] = job
        self._send_queue.append(job.id)
        self._pump_send()
        self.queue_changed.emit()
        return job.id

    def restore(self):
        restored = 0
        for job in load_unfinished():
            self._jobs[job.id] = job
            if job.kind != "screenshot" and job.payload is None and job.event is not None:
                job.status = "queued"
                save_job(job)
                self._capture_queue.append(job.id)
                restored += 1
                continue
            if job.photo_path and not os.path.exists(job.photo_path):
                self._finish_job(job, "failed", "[ERROR] Файл скриншота не найден.")
                continue
            if job.kind != "screenshot" and job.payload is None:
                self._finish_job(job, "failed", "[ERROR] Не удалось восстановить операцию.")
                continue
            job.status = "retry" if job.failures else "captured"
            save_job(job)
            restored += 1
            delay = 0
            if job.next_retry_at:
                delay = max(0, job.next_retry_at - tm.time())
            if delay:
                QTimer.singleShot(int(delay * 1000), lambda job_id=job.id: self._queue_send(job_id))
            else:
                self._send_queue.append(job.id)
        if restored:
            self.log_signal.emit(f"[SYSTEM] Восстановлено незавершённых операций: {restored}")
        if self._capture_queue and not self._busy:
            self._process_next(immediate=True)
        self._pump_send()

    def stop(self):
        self._stopped = True
        for job_id, job in self._jobs.items():
            if job.status in ("queued", "captured", "sending", "retry"):
                if job.status == "sending":
                    job.status = "retry"
                save_job(job)
        for worker in (self._worker, self._active_sender):
            if worker is not None:
                try:
                    worker.stop()
                except Exception:
                    pass

    @staticmethod
    def _destination(platform_name: str) -> str:
        if platform_name == "telegram":
            return str(g.chat_id or "")
        return str(g.vk_user_id or "")

    def _process_next(self, immediate=False):
        if self._stopped or self._busy or not self._capture_queue:
            return
        job_id = self._capture_queue.pop(0)
        self._busy = True
        delay = 0 if immediate else int(self.processing_delay * 1000)
        QTimer.singleShot(delay, lambda: self._start_capture(job_id))

    def _start_capture(self, job_id):
        if self._stopped:
            return
        job = self._jobs.get(job_id)
        if job is None or job.event is None:
            self._finish_capture()
            return
        try:
            self._prepare_handled = False
            if job.event.needs_screenshot:
                self.log_signal.emit("[SYSTEM] Создание скриншота...")
                self._worker = CaptureThread(job.event)
            else:
                self._worker = KickPrepareThread(job.event)
            self._worker.job_id = job_id
            self._worker.finished_signal.connect(self._on_prepared, Qt.UniqueConnection)
            self._worker.start()
        except Exception as e:
            self._finish_job(job, "failed", f"[ERROR] Ошибка при запуске операции {job.kind}: {e}")
            self._finish_capture()

    def _on_prepared(self, payload):
        if self._stopped or self._prepare_handled:
            return
        self._prepare_handled = True
        worker = self._worker
        job_id = getattr(worker, "job_id", None)
        job = self._jobs.get(job_id)
        if job is None:
            self._finish_capture()
            return
        if job.status == "rejected":
            self._finish_capture()
            return
        if payload is None:
            self.sound_signal.emit("error")
            self._finish_job(job, "failed", f"[ERROR] Не удалось подготовить {job.kind}.")
            self._finish_capture()
            return

        job.payload = payload
        if payload.photoid:
            job.photo_path = screenshot_path(payload.photoid)
            self._save_thumbnail(job)
        job.status = "captured"
        if not job.stats_counted:
            self._count_stats(payload)
            job.stats_counted = True
        if not job.vk_random_id:
            job.vk_random_id = job.vk_state().random_id
        save_job(job)

        if payload.event_type != PunishmentType.KICK:
            self.sound_signal.emit("capture")

        # Capture is done. The next punishment can start while this one is still sending.
        self._send_queue.append(job.id)
        self._pump_send()
        self._finish_capture()

    def _count_stats(self, payload: SendPayload):
        if payload.event_type == PunishmentType.MUTE:
            g.all_mutes += 1
        elif payload.event_type == PunishmentType.WARN:
            g.all_warns += 1
        elif payload.event_type == PunishmentType.KICK:
            g.all_kicks += 1
        self.stats_signal.emit(payload.event_type.value)

    def _queue_send(self, job_id):
        job = self._jobs.get(job_id)
        if self._stopped or job is None or job.status == "rejected":
            return
        if job_id not in self._send_queue and job_id != self._active_job_id:
            self._send_queue.append(job_id)
        self._pump_send()

    def _pump_send(self):
        if self._stopped or self._active_sender is not None or not self._send_queue:
            return
        job_id = self._send_queue.pop(0)
        job = self._jobs.get(job_id)
        if job is None or job.status in ("sent", "failed", "rejected"):
            self._pump_send()
            return
        sender = self._make_sender(job)
        job.status = "sending"
        save_job(job)
        self._active_job_id = job_id
        self._active_sender = sender
        sender.finished.connect(self._attempt_finished, Qt.QueuedConnection)
        sender.start()

    def _make_sender(self, job):
        if job.kind == "screenshot":
            sender = MessageSenderThread(
                "screenshot",
                job.platform,
                job.photo_path,
                vk_user_id=job.destination if job.platform != "telegram" else "",
            )
            if job.platform == "telegram":
                sender.chat_id = job.destination
        else:
            sender = MessageSenderThread(
                job.kind,
                job.platform,
                payload=job.payload,
                vk_user_id=job.destination if job.platform != "telegram" else "",
            )
            if job.platform == "telegram" and job.payload is not None:
                job.payload.user_id = job.destination or job.payload.user_id
        sender.vk_state = job.vk_state()
        sender.failures = job.failures
        sender.job_id = job.id
        return sender

    def _attempt_finished(self):
        sender = self.sender()
        if self._stopped or sender is not self._active_sender:
            return
        job = self._jobs.get(self._active_job_id)
        self._active_sender = None
        self._active_job_id = None
        if job is None:
            self._pump_send()
            return

        job.failures = sender.failures
        job.vk_random_id = sender.vk_state.random_id
        job.vk_uploaded = sender.vk_state.uploaded
        job.vk_use_jpeg = sender.vk_state.use_jpeg
        ok, message = sender.result
        if job.status == "rejected":
            if ok:
                self._finish_job(job, "sent", message)
            else:
                self._finish_job(job, "rejected", "")
            self.queue_changed.emit()
            self._pump_send()
            return
        if sender.retry_delay is not None:
            job.status = "retry"
            job.next_retry_at = tm.time() + sender.retry_delay
            job.result_message = message
            save_job(job)
            if sender.failures == 1:
                self.sound_signal.emit("error")
            if sender.failures >= 2:
                self.warning_signal.emit(
                    f'[WARNING] {message.removeprefix("[ERROR] ")} Повтор через {sender.retry_delay} сек.'
                )
            QTimer.singleShot(sender.retry_delay * 1000, lambda job_id=job.id: self._queue_send(job_id))
            self.queue_changed.emit()
        elif ok:
            self.sound_signal.emit("success")
            self._finish_job(job, "sent", message)
            self.queue_changed.emit()
        else:
            self.sound_signal.emit("error")
            self._finish_job(job, "failed", message or "[ERROR] Не удалось выполнить отправку.")
            self.queue_changed.emit()
        self._pump_send()

    def _finish_job(self, job, status, message):
        job.status = status
        job.result_message = message
        job.next_retry_at = None
        job.finished_at = tm.time()
        save_job(job)
        self._history.append(job)
        if message:
            self.log_signal.emit(message)

    @staticmethod
    def _detected_message(event: ModerationEvent) -> str:
        nick = clean_html(event.target_html).split("┃")[0].strip() or "игрока"
        if event.event_type == PunishmentType.WARN:
            return f"[SYSTEM] Обнаружено предупреждение игрока {nick}."
        if event.event_type == PunishmentType.KICK:
            return f"[SYSTEM] Обнаружен кик игрока {nick}."
        return f"[SYSTEM] Обнаружен мут игрока {nick}."

    def _finish_capture(self):
        self._busy = False
        self._worker = None
        self._prepare_handled = False
        QTimer.singleShot(500, self._process_next)
