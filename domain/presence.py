import os
import uuid

import requests

from core.paths import data_path

# Project URL and anon key are filled after the Supabase project is created.
SUPABASE_URL = "https://sbgqdjrapvqbbufrlfws.supabase.co"
SUPABASE_ANON_KEY = "sb_publishable_FCQBJDlOPxxREWZ64QK4UA_MKmQuj5k"

PING_INTERVAL_MS = 60_000


def install_id() -> str:
    path = data_path("install_id.txt")
    if os.path.exists(path):
        with open(path, encoding="utf-8") as handle:
            value = handle.read().strip()
        if value:
            return value
    value = uuid.uuid4().hex
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(value)
    return value


def configured() -> bool:
    return bool(SUPABASE_URL and SUPABASE_ANON_KEY)


def _headers():
    return {
        "apikey": SUPABASE_ANON_KEY,
        "Authorization": f"Bearer {SUPABASE_ANON_KEY}",
        "Content-Type": "application/json",
    }


def ping_and_stats():
    if not configured():
        return None
    base = SUPABASE_URL.rstrip("/")
    requests.post(
        f"{base}/rest/v1/rpc/heartbeat",
        headers=_headers(),
        json={"p_install_id": install_id()},
        timeout=10,
    ).raise_for_status()
    response = requests.post(
        f"{base}/rest/v1/rpc/presence_stats",
        headers=_headers(),
        json={},
        timeout=10,
    )
    response.raise_for_status()
    rows = response.json()
    if not rows:
        return None
    row = rows[0]
    return int(row["online"]), int(row["total"])
