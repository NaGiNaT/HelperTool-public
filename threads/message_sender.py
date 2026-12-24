import os

from PyQt5.QtCore import QThread

import core.globals as g
from domain.events import PunishmentType
from domain.notifier import SendPayload, TelegramNotifier, VkNotifier
from domain.worker_client import DeliveryError, VkDelivery


RETRY_DELAYS = (3, 10, 30, 60, 300)


class MessageSenderThread(QThread):
    """One network attempt per start(); the Qt event loop schedules retries."""

    def __init__(self, send_type, platform_name, *args, payload: SendPayload = None, vk_user_id: str = ''):
        super().__init__()
        self.send_type = send_type
        self.platform = platform_name
        self.args = args
        self.payload = payload
        self.vk_user_id = vk_user_id or g.vk_user_id
        self.bot_token = g.bot_id
        self.chat_id = g.chat_id
        self.vk_state = VkDelivery()
        self.failures = 0
        self.job_id = None
        self.retry_delay = None
        self.result = (False, '')
        self.should_stop = False
        self._tg = TelegramNotifier()
        self._vk = VkNotifier()

    def stop(self):
        self.should_stop = True
        if self.isRunning():
            self.wait(2000)

    def _stopped(self):
        return self.should_stop

    def run(self):
        self.retry_delay = None
        try:
            self.result = self._attempt()
        except DeliveryError as error:
            if error.retry:
                delay = RETRY_DELAYS[min(self.failures, len(RETRY_DELAYS) - 1)]
                self.retry_delay = max(delay, error.retry_after)
                self.failures += 1
            self.result = False, f'[ERROR] Ошибка отправки: {error}.'
        except OSError:
            self.result = False, '[ERROR] Не удалось прочитать скриншот.'
            filename = self.args[0] if self.send_type == 'screenshot' and self.args else None
            if filename and os.path.exists(filename):
                delay = RETRY_DELAYS[min(self.failures, len(RETRY_DELAYS) - 1)]
                self.retry_delay = delay
                self.failures += 1
        except Exception:
            self.result = False, '[ERROR] Не удалось выполнить отправку.'

    def _attempt(self):
        if self.send_type == 'screenshot':
            filename = self.args[0] if self.args else None
            if not filename:
                raise DeliveryError('Нет файла скриншота')
            if self.platform == 'telegram':
                return self._tg.send_screenshot(
                    filename, self.bot_token, self.chat_id, should_stop=self._stopped
                )
            return self._vk.send_screenshot(
                filename, self.vk_user_id, should_stop=self._stopped, state=self.vk_state
            )
        payload = self.payload or self._payload_from_legacy_args()
        if self.platform == 'telegram':
            return self._tg.send_punishment(payload, should_stop=self._stopped, bot_token=self.bot_token)
        return self._vk.send_punishment(
            payload, vk_user_id=self.vk_user_id, should_stop=self._stopped, state=self.vk_state
        )

    def _payload_from_legacy_args(self) -> SendPayload:
        event_type = PunishmentType(self.send_type)
        if event_type == PunishmentType.KICK:
            vk_uid, user_id, full_nick, nick, reason, dating, timing = self.args
            return SendPayload(
                event_type=event_type,
                user_id=str(user_id),
                moderator_html=full_nick,
                target_html=nick,
                reason=reason,
                dating=dating,
                timing=timing,
            )
        vk_uid, user_id, full_nick, photoid, nick, reason, dating, timing = self.args
        return SendPayload(
            event_type=event_type,
            user_id=str(user_id),
            moderator_html=full_nick,
            target_html=nick,
            reason=reason,
            dating=dating,
            timing=timing,
            photoid=str(photoid),
        )
