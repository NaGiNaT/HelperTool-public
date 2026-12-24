import json
import time
from dataclasses import dataclass
from typing import Optional
from uuid import uuid4

from core.database import connect, init_schema
from domain.events import ModerationEvent, PunishmentType
from domain.notifier import SendPayload
from domain.worker_client import VkDelivery

UNFINISHED = ("queued", "captured", "sending", "retry")


@dataclass
class OperationJob:
    id: str
    kind: str
    status: str
    platform: str
    destination: str
    photo_path: Optional[str] = None
    payload: Optional[SendPayload] = None
    event: Optional[ModerationEvent] = None
    vk_random_id: Optional[int] = None
    vk_uploaded: Optional[dict] = None
    vk_use_jpeg: bool = False
    failures: int = 0
    next_retry_at: Optional[float] = None
    result_message: str = ""
    stats_counted: bool = False
    created_at: float = 0
    updated_at: float = 0
    finished_at: Optional[float] = None

    def vk_state(self) -> VkDelivery:
        state = VkDelivery()
        if self.vk_random_id:
            state.random_id = self.vk_random_id
        state.uploaded = self.vk_uploaded
        state.use_jpeg = self.vk_use_jpeg
        return state


def _payload_to_json(payload: Optional[SendPayload]) -> Optional[str]:
    if payload is None:
        return None
    return json.dumps({
        "event_type": payload.event_type.value,
        "user_id": payload.user_id,
        "moderator_html": payload.moderator_html,
        "target_html": payload.target_html,
        "reason": payload.reason,
        "dating": payload.dating,
        "timing": payload.timing,
        "photoid": payload.photoid,
    }, ensure_ascii=False)


def _payload_from_json(raw: Optional[str]) -> Optional[SendPayload]:
    if not raw:
        return None
    data = json.loads(raw)
    return SendPayload(
        event_type=PunishmentType(data["event_type"]),
        user_id=data["user_id"],
        moderator_html=data["moderator_html"],
        target_html=data["target_html"],
        reason=data["reason"],
        dating=data["dating"],
        timing=data["timing"],
        photoid=data.get("photoid"),
    )


def _event_to_json(event: Optional[ModerationEvent]) -> Optional[str]:
    if event is None:
        return None
    return json.dumps({
        "event_type": event.event_type.value,
        "line": event.line,
        "moderator_html": event.moderator_html,
        "target_html": event.target_html,
        "reason": event.reason,
        "needs_screenshot": event.needs_screenshot,
        "dating": event.dating,
        "timing": event.timing,
    }, ensure_ascii=False)


def _event_from_json(raw: Optional[str]) -> Optional[ModerationEvent]:
    if not raw:
        return None
    data = json.loads(raw)
    return ModerationEvent(
        event_type=PunishmentType(data["event_type"]),
        line=data["line"],
        moderator_html=data["moderator_html"],
        target_html=data["target_html"],
        reason=data["reason"],
        needs_screenshot=data["needs_screenshot"],
        dating=data.get("dating"),
        timing=data.get("timing"),
    )


def _row_to_job(row) -> OperationJob:
    uploaded = json.loads(row["vk_uploaded_json"]) if row["vk_uploaded_json"] else None
    return OperationJob(
        id=row["id"],
        kind=row["kind"],
        status=row["status"],
        platform=row["platform"],
        destination=row["destination"],
        photo_path=row["photo_path"],
        payload=_payload_from_json(row["payload_json"]),
        event=_event_from_json(row["event_json"]),
        vk_random_id=row["vk_random_id"],
        vk_uploaded=uploaded,
        vk_use_jpeg=bool(row["vk_use_jpeg"]),
        failures=row["failures"],
        next_retry_at=row["next_retry_at"],
        result_message=row["result_message"] or "",
        stats_counted=bool(row["stats_counted"]),
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        finished_at=row["finished_at"],
    )


def new_job(kind: str, platform: str, destination: str, **fields) -> OperationJob:
    now = time.time()
    job = OperationJob(
        id=uuid4().hex,
        kind=kind,
        status=fields.pop("status", "queued"),
        platform=platform,
        destination=destination,
        created_at=now,
        updated_at=now,
        **fields,
    )
    save_job(job)
    return job


def save_job(job: OperationJob):
    init_schema()
    job.updated_at = time.time()
    with connect() as conn:
        conn.execute(
            """
            INSERT INTO operations (
                id, kind, status, platform, destination, photo_path, payload_json, event_json,
                vk_random_id, vk_uploaded_json, vk_use_jpeg, failures, next_retry_at,
                result_message, stats_counted, created_at, updated_at, finished_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                kind=excluded.kind,
                status=excluded.status,
                platform=excluded.platform,
                destination=excluded.destination,
                photo_path=excluded.photo_path,
                payload_json=excluded.payload_json,
                event_json=excluded.event_json,
                vk_random_id=excluded.vk_random_id,
                vk_uploaded_json=excluded.vk_uploaded_json,
                vk_use_jpeg=excluded.vk_use_jpeg,
                failures=excluded.failures,
                next_retry_at=excluded.next_retry_at,
                result_message=excluded.result_message,
                stats_counted=excluded.stats_counted,
                updated_at=excluded.updated_at,
                finished_at=excluded.finished_at
            """,
            (
                job.id, job.kind, job.status, job.platform, job.destination, job.photo_path,
                _payload_to_json(job.payload), _event_to_json(job.event), job.vk_random_id,
                json.dumps(job.vk_uploaded, ensure_ascii=False) if job.vk_uploaded else None,
                int(job.vk_use_jpeg), job.failures, job.next_retry_at, job.result_message,
                int(job.stats_counted), job.created_at, job.updated_at, job.finished_at,
            ),
        )


def load_unfinished() -> list:
    init_schema()
    placeholders = ",".join("?" for _ in UNFINISHED)
    with connect() as conn:
        rows = conn.execute(
            f"SELECT * FROM operations WHERE status IN ({placeholders}) ORDER BY created_at",
            UNFINISHED,
        ).fetchall()
    return [_row_to_job(row) for row in rows]


def load_finished_since(since: float) -> list:
    init_schema()
    with connect() as conn:
        rows = conn.execute(
            """
            SELECT * FROM operations
            WHERE status IN ('sent', 'failed') AND finished_at >= ?
            ORDER BY finished_at
            """,
            (since,),
        ).fetchall()
    return [_row_to_job(row) for row in rows]
