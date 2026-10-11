import os

import requests


WORKER_URL = "https://helpertool-send.hiflexhelp.workers.dev"
APP_SECRET = "MNviKL4O9kEQ7fhiXWSGOYGwQge_3n"


def load_app_secret() -> str:
    return APP_SECRET


def _raise_for_response(response: requests.Response, action: str):
    if response.status_code == 200:
        return
    detail = (response.text or "").strip().replace("\n", " ")[:180]
    raise RuntimeError(f"Функция не приняла {action}: {response.status_code} {detail}".strip())


def _post_worker(payload: dict, action: str, timeout: int = 30) -> dict:
    response = requests.post(
        WORKER_URL,
        json=payload,
        headers={"Authorization": f"Bearer {load_app_secret()}"},
        timeout=timeout,
    )
    _raise_for_response(response, action)
    try:
        data = response.json()
    except Exception:
        data = {}
    return data if isinstance(data, dict) else {}


def send_tg_log(text: str):
    _post_worker({"action": "tg_log", "text": text}, "копию в лог")


def send_vk_message(peer_id: str, text: str, photo_path: str = None):
    payload = {"action": "vk_message", "peer_id": str(peer_id), "text": text}
    if photo_path:
        server = _post_worker(
            {"action": "vk_upload_server", "peer_id": str(peer_id)},
            "адрес загрузки ВК",
        )
        upload_url = server.get("upload_url") or ""
        if not upload_url:
            raise RuntimeError("ВК не выдал адрес для скриншота")
        session = requests.Session()
        session.headers.pop("User-Agent", None)
        with open(photo_path, "rb") as photo:
            uploaded = session.post(
                upload_url,
                files={"file0": ("file0.png", photo)},
                timeout=60,
            )
        uploaded.raise_for_status()
        uploaded_data = uploaded.json()
        photo_value = uploaded_data.get("photo") if isinstance(uploaded_data, dict) else None
        if not photo_value or photo_value == "[]":
            detail = (uploaded.text or "").strip().replace("\n", " ")[:180]
            raise RuntimeError(f"ВК не принял скриншот: {detail}".strip())
        payload["uploaded_photo"] = uploaded_data.get("photo")
        payload["uploaded_server"] = uploaded_data.get("server")
        payload["uploaded_hash"] = uploaded_data.get("hash")
    _post_worker(payload, "сообщение ВК")
