import os
import re
from dataclasses import dataclass
from typing import Optional

import requests
import telebot

import core.globals as g
from core.paths import screenshot_path
from core.settings import load_settings
from domain.events import LABELS, PunishmentType
from domain.worker_client import DeliveryError, VkDelivery, send_tg_log, send_vk_message


@dataclass
class SendPayload:
    event_type: PunishmentType
    user_id: str
    moderator_html: str
    target_html: str
    reason: str
    dating: str
    timing: str
    photoid: Optional[str] = None


def clean_html(text: str) -> str:
    return re.sub(r'<.*?>', '', text or '')


def build_telegram_user_text(payload: SendPayload) -> str:
    label = LABELS[payload.event_type]['ru']
    return (
        f'Ник: {payload.target_html}\n'
        f'Тип наказания: {label}\n'
        f'Причина: {payload.reason}\n'
        f'Дата: {payload.dating}\n'
        f'Время: {payload.timing}\n\n'
        f'<em>С любовью, NaGiNaT❤️</em>'
    )


def build_telegram_log_text(payload: SendPayload) -> str:
    label = LABELS[payload.event_type]['ru']
    return (
        f'Блюститель: {payload.moderator_html}\n\n'
        f'Ник: {payload.target_html}\n'
        f'Тип наказания: {label}\n'
        f'Причина: {payload.reason}\n'
        f'Дата: {payload.dating}\n'
        f'Время: {payload.timing}\n\n'
        f'<em>С любовью, NaGiNaT❤️</em>'
    )


def build_vk_text(payload: SendPayload) -> str:
    title = LABELS[payload.event_type]['vk_title']
    return (
        f'{title}\n\n'
        f'Блюститель: {clean_html(payload.moderator_html)}\n'
        f'Ник: {clean_html(payload.target_html)}\n'
        f'Причина: {payload.reason}\n'
        f'Дата: {payload.dating}\n'
        f'Время: {payload.timing}\n\n'
        f'С любовью, NaGiNaT❤️'
    )


def _remove_delivered(path):
    if path:
        try:
            os.remove(path)
        except OSError:
            # Never repeat a confirmed send because the file is locked.
            pass


def _punishment_photo(payload):
    if payload.event_type == PunishmentType.KICK:
        return None
    if not payload.photoid:
        raise DeliveryError('Не найден скриншот наказания')
    return screenshot_path(payload.photoid)


def telegram_error(exc):
    # Telegram embeds the bot token in the URL. Never display the raw exception.
    if isinstance(exc, requests.ConnectTimeout):
        return DeliveryError('Telegram: не удалось подключиться', retry=True)
    if isinstance(exc, requests.RequestException):
        return DeliveryError('Telegram: связь прервана, доставка не подтверждена')
    code = getattr(exc, 'error_code', None)
    if code == 429:
        params = exc.result_json.get('parameters', {})
        return DeliveryError('Telegram: слишком много запросов', retry=True,
                             retry_after=int(params.get('retry_after', 0)))
    if code in (400, 401, 403) or isinstance(exc, ValueError):
        return DeliveryError('Проверьте токен, TG ID и доступ бота к чату')
    return DeliveryError('Telegram не подтвердил отправку')


class TelegramNotifier:
    def _send(self, token, chat, text, photo_path):
        try:
            bot = telebot.TeleBot(str(token))
            if photo_path:
                with open(photo_path, 'rb') as photo:
                    bot.send_photo(int(chat), photo, text, parse_mode='html')
            else:
                bot.send_message(int(chat), text, parse_mode='html')
        except (requests.RequestException, telebot.apihelper.ApiException, ValueError) as exc:
            raise telegram_error(exc) from None
        _remove_delivered(photo_path)

    def send_punishment(self, payload: SendPayload, should_stop=None, *, bot_token=None) -> tuple:
        if should_stop and should_stop():
            return False, ''
        self._send(bot_token if bot_token is not None else g.bot_id, payload.user_id,
                   build_telegram_user_text(payload), _punishment_photo(payload))
        meta = LABELS[payload.event_type]
        try:
            send_tg_log(build_telegram_log_text(payload))
        except DeliveryError:
            return True, meta['sent_tg'] + ' [WARNING] Служебная копия не подтверждена.'
        return True, meta['sent_tg']

    def send_screenshot(self, filename: str, bot_token: str, chat: str, should_stop=None) -> tuple:
        if should_stop and should_stop():
            return False, ''
        self._send(bot_token, chat, '<em>С любовью, NaGiNaT❤️</em>', filename)
        return True, '[SUCCESS] Скриншот успешно отправлен в Telegram.'


class VkNotifier:
    def send_punishment(self, payload: SendPayload, vk_user_id: str = '', should_stop=None,
                        *, state: Optional[VkDelivery] = None) -> tuple:
        if should_stop and should_stop():
            return False, ''
        photo_path = _punishment_photo(payload)
        send_vk_message(vk_user_id or load_settings().vk_user_id, build_vk_text(payload),
                        photo_path, state=state)
        _remove_delivered(photo_path)
        return True, LABELS[payload.event_type]['sent_vk']

    def send_screenshot(self, filename: str, vk_user_id: str = '', should_stop=None,
                        *, state: Optional[VkDelivery] = None) -> tuple:
        if should_stop and should_stop():
            return False, ''
        send_vk_message(vk_user_id or load_settings().vk_user_id,
                        '📸 Скриншот по запросу\nС любовью, NaGiNaT❤️', filename, state=state)
        _remove_delivered(filename)
        return True, '[SUCCESS] Скриншот успешно отправлен во ВКонтакте.'
