from dataclasses import dataclass
from enum import Enum
from typing import Optional


class PunishmentType(str, Enum):
    MUTE = 'mute'
    WARN = 'warn'
    KICK = 'kick'


@dataclass
class ModerationEvent:
    event_type: PunishmentType
    line: str
    moderator_html: str
    target_html: str
    reason: str
    needs_screenshot: bool
    dating: Optional[str] = None
    timing: Optional[str] = None


LABELS = {
    PunishmentType.MUTE: {
        'ru': 'Мут',
        'vk_title': '🛑 Мут',
        'sent_tg': '[SUCCESS] Мут успешно отправлен в Telegram.',
        'sent_vk': '[SUCCESS] Мут успешно отправлен во ВКонтакте.',
    },
    PunishmentType.WARN: {
        'ru': 'Предупреждение',
        'vk_title': '⚠️ Предупреждение',
        'sent_tg': '[SUCCESS] Предупреждение успешно отправлено в Telegram.',
        'sent_vk': '[SUCCESS] Предупреждение успешно отправлено во ВКонтакте.',
    },
    PunishmentType.KICK: {
        'ru': 'Кик',
        'vk_title': '👢 Кик',
        'sent_tg': '[SUCCESS] Кик успешно отправлен в Telegram.',
        'sent_vk': '[SUCCESS] Кик успешно отправлен во ВКонтакте.',
    },
}
