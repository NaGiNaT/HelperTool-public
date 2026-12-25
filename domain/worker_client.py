import io
import secrets
from dataclasses import dataclass, field
from typing import Optional
from urllib.parse import urlsplit

import requests
from PIL import Image


WORKER_URL = "https://functions.yandexcloud.net/d4eop701l4hij3ajbhi0"
APP_SECRET = "MNviKL4O9kEQ7fhiXWSGOYGwQge_3n"
VK_API = "https://api.vk.com/method/"
VK_VERSION = "5.199"
_vk_token_cache = None


def load_app_secret() -> str:
    return APP_SECRET


class DeliveryError(RuntimeError):
    """Only user-safe messages: HTTP exceptions may contain signed URLs or tokens."""

    def __init__(self, message, *, retry=False, retry_after=0, renew_upload=False):
        super().__init__(message)
        self.retry = retry
        self.retry_after = retry_after
        self.renew_upload = renew_upload


@dataclass
class VkDelivery:
    # One instance per message, not per HTTP request.
    random_id: int = field(default_factory=lambda: secrets.randbelow(2_147_483_647) + 1)
    uploaded: Optional[dict] = None
    attachment: str = ""
    use_jpeg: bool = False


def _vk_error(data, status, retry_after):
    stages = {
        'photos.getMessagesUploadServer': 'получение адреса загрузки',
        'photos.saveMessagesPhoto': 'сохранение фото',
        'messages.send': 'отправка сообщения',
    }
    stage = data.get('stage')
    code = data.get('vk_code')
    if not isinstance(stage, str) or stage not in stages or not isinstance(code, int):
        return
    renew = stage == 'photos.saveMessagesPhoto' and status == 409
    reason = {
        5: 'ошибка авторизации бота',
        7: 'недостаточно прав бота',
        15: 'доступ запрещён',
        100: 'проверьте данные получателя',
        901: 'разрешите сообщения от сообщества',
        902: 'проверьте настройки приватности получателя',
    }.get(code, 'временная ошибка сервера' if status >= 500 else 'запрос отклонён')
    if renew:
        reason = 'нужно загрузить фото заново'
    elif status == 429:
        reason = 'слишком много запросов'
    suffix = f' (код {code})' if code else ''
    raise DeliveryError(f'ВК ({stages[stage]}): {reason}{suffix}',
                        retry=renew or status == 429 or status >= 500,
                        retry_after=retry_after, renew_upload=renew)


def _post_json(post, url, stage, *, upload=False, **kwargs):
    try:
        response = post(url, allow_redirects=False, **kwargs)
    except requests.exceptions.SSLError as exc:
        if 'CERTIFICATE_VERIFY_FAILED' in str(exc):
            raise DeliveryError(f'{stage}: не удалось проверить сертификат сервера') from None
        raise DeliveryError(f'{stage}: прервано защищённое соединение', retry=True) from None
    except (requests.Timeout, TimeoutError):
        raise DeliveryError(f'{stage}: сервер не ответил вовремя', retry=True) from None
    except (requests.RequestException, ConnectionError):
        raise DeliveryError(f'{stage}: соединение прервано', retry=True) from None

    status = response.status_code
    try:
        data = response.json()
    except ValueError:
        data = None
    if status != 200:
        retry = status in (408, 425, 429) or 500 <= status < 600
        # A signed VK upload link can expire. Worker authentication errors are final.
        if upload and status in (403, 404, 405, 410, 413):
            retry = True
        try:
            delay = int(response.headers.get('Retry-After', 0))
        except (ValueError, TypeError):
            delay = 0
        delay = max(0, min(delay, 86400))
        if not upload and isinstance(data, dict):
            _vk_error(data, status, delay)
        detail = {
            401: 'отказано в доступе', 403: 'доступ запрещён',
            413: 'слишком большой файл', 429: 'слишком много запросов',
        }.get(status, 'ошибка сервера' if status >= 500 else 'запрос отклонён')
        raise DeliveryError(f'{stage}: {detail} (HTTP {status})', retry=retry, retry_after=delay)
    if not isinstance(data, dict):
        raise DeliveryError(f'{stage}: некорректный ответ сервера', retry=True)
    return data


def _post_worker(payload: dict, action: str) -> dict:
    if not WORKER_URL:
        raise DeliveryError('Yandex Cloud: адрес функции ещё не задан')
    data = _post_json(
        requests.post, WORKER_URL, f'Yandex Cloud ({action})',
        json=payload,
        headers={"X-App-Secret": load_app_secret()},
        timeout=(8, 30),
    )
    if data.get('ok') is not True:
        raise DeliveryError(f'Yandex Cloud: нет подтверждения ({action})', retry=True)
    return data


def _vk_token():
    global _vk_token_cache
    if _vk_token_cache:
        return _vk_token_cache
    data = _post_worker({"action": "vk_token"}, "токен ВК")
    token = data.get("token")
    if not isinstance(token, str) or not token.strip():
        raise DeliveryError("Yandex Cloud: нет токена ВК", retry=True)
    _vk_token_cache = token.strip()
    return _vk_token_cache


def _vk_api_error(method, code, status=400):
    stages = {
        "photos.getMessagesUploadServer": "получение адреса загрузки",
        "photos.saveMessagesPhoto": "сохранение фото",
        "messages.send": "отправка сообщения",
    }
    stage = stages.get(method, method)
    renew = method == "photos.saveMessagesPhoto" and code in (100, 121, 129)
    reason = {
        5: "ошибка авторизации бота",
        7: "недостаточно прав бота",
        15: "доступ запрещён",
        100: "проверьте данные получателя",
        901: "разрешите сообщения от сообщества",
        902: "проверьте настройки приватности получателя",
    }.get(code, "временная ошибка сервера" if status >= 500 else "запрос отклонён")
    if renew:
        reason = "нужно загрузить фото заново"
    elif status == 429 or code in (6, 9, 29):
        reason = "слишком много запросов"
    retry = renew or status == 429 or status >= 500 or code in (1, 6, 9, 10, 29)
    suffix = f" (код {code})" if code else ""
    raise DeliveryError(
        f"ВК ({stage}): {reason}{suffix}",
        retry=retry,
        renew_upload=renew,
    )


def _vk_call(method, fields):
    payload = {"access_token": _vk_token(), "v": VK_VERSION}
    for key, value in fields.items():
        if value not in (None, ""):
            payload[key] = value
    try:
        response = requests.post(VK_API + method, data=payload, timeout=(8, 30))
    except requests.exceptions.SSLError as exc:
        if "CERTIFICATE_VERIFY_FAILED" in str(exc):
            raise DeliveryError(f"ВК ({method}): не удалось проверить сертификат сервера") from None
        raise DeliveryError(f"ВК ({method}): прервано защищённое соединение", retry=True) from None
    except (requests.Timeout, TimeoutError):
        raise DeliveryError(f"ВК ({method}): сервер не ответил вовремя", retry=True) from None
    except (requests.RequestException, ConnectionError):
        raise DeliveryError(f"ВК ({method}): соединение прервано", retry=True) from None

    status = response.status_code
    try:
        data = response.json()
    except ValueError:
        data = None
    if status != 200 or not isinstance(data, dict):
        retry = status in (408, 425, 429) or 500 <= status < 600
        raise DeliveryError(f"ВК ({method}): запрос отклонён (HTTP {status})", retry=retry)
    error = data.get("error")
    if isinstance(error, dict):
        code = int(error.get("error_code") or 0)
        mapped = 409 if method == "photos.saveMessagesPhoto" and code in (100, 121, 129) else (
            429 if code in (6, 9, 29) else (502 if code in (1, 10) else 400)
        )
        if code == 5:
            global _vk_token_cache
            _vk_token_cache = None
        _vk_api_error(method, code, mapped)
    return data.get("response")


def _jpeg_copy(path):
    # Original PNG stays untouched, even if conversion or the next request fails.
    buf = io.BytesIO()
    with Image.open(path) as image:
        image.convert('RGB').save(buf, 'JPEG', quality=95, subsampling=0)
    buf.seek(0)
    return buf


def _upload_photo(url, path, jpeg):
    try:
        parts = urlsplit(url)
        host = parts.hostname or ''
    except ValueError:
        raise DeliveryError('ВК: некорректный адрес загрузки') from None
    if parts.scheme != 'https' or not host.endswith(('.vk.com', '.vk.ru', '.userapi.com')):
        raise DeliveryError('ВК: недопустимый адрес загрузки')

    name, mime = ('screenshot.jpg', 'image/jpeg') if jpeg else ('screenshot.png', 'image/png')
    with (_jpeg_copy(path) if jpeg else open(path, 'rb')) as photo:
        data = _post_json(
            requests.post, url, 'ВК (загрузка фото)', upload=True,
            files={'photo': (name, photo, mime)}, timeout=(8, 60),
        )
    photo = data.get('photo')
    if (not isinstance(photo, str) or photo.strip() in ('', '[]', 'null')
            or not str(data.get('server', '')).isdigit() or not data.get('hash')):
        raise DeliveryError('ВК не подтвердил загрузку скриншота', retry=True)
    return {'uploaded_photo': photo, 'uploaded_server': data['server'], 'uploaded_hash': data['hash']}


def send_vk_message(peer_id: str, text: str, photo_path: str = None, *, state=None):
    """One attempt. Reuse state on retry, including after a lost send acknowledgement."""
    peer = str(peer_id).strip()
    if not peer.isascii() or not peer.isdigit() or int(peer) <= 0:
        raise DeliveryError('Проверьте VK ID в настройках')
    if state is None:
        state = VkDelivery()
    if photo_path and not state.uploaded:
        server = _vk_call("photos.getMessagesUploadServer", {"peer_id": peer})
        url = server.get("upload_url") if isinstance(server, dict) else None
        if not isinstance(url, str) or not url:
            raise DeliveryError('ВК не выдал адрес для скриншота', retry=True)
        try:
            state.uploaded = _upload_photo(url, photo_path, state.use_jpeg)
        except DeliveryError as exc:
            if exc.retry:
                state.use_jpeg = True
            raise
    attachment = state.attachment
    if photo_path and not attachment:
        try:
            saved = _vk_call("photos.saveMessagesPhoto", {
                "photo": state.uploaded["uploaded_photo"],
                "server": state.uploaded["uploaded_server"],
                "hash": state.uploaded["uploaded_hash"],
            })
        except DeliveryError as exc:
            if exc.renew_upload:
                state.uploaded = None
                state.attachment = ""
            raise
        photo = saved[0] if isinstance(saved, list) and saved else None
        if not isinstance(photo, dict) or not photo.get("owner_id") or not photo.get("id"):
            state.uploaded = None
            state.attachment = ""
            raise DeliveryError("ВК (сохранение фото): нужно загрузить фото заново", retry=True, renew_upload=True)
        attachment = f"photo{photo['owner_id']}_{photo['id']}"
        state.attachment = attachment
    message_id = _vk_call("messages.send", {
        "peer_id": peer,
        "random_id": str(state.random_id),
        "message": text,
        "attachment": attachment,
    })
    if not isinstance(message_id, int) or message_id <= 0:
        raise DeliveryError("ВК (отправка сообщения): нет подтверждения", retry=True)
