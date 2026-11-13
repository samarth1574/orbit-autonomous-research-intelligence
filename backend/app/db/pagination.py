"""Opaque keyset cursors over `(created_at DESC, id DESC)` (api-design §1)."""

from __future__ import annotations

import base64
import binascii
import json
import uuid
from datetime import datetime

from sqlalchemy import Select, and_, or_
from sqlalchemy.orm import InstrumentedAttribute

from app.core.errors import AppError, ErrorCode

DEFAULT_LIMIT = 20
MAX_LIMIT = 100


def encode_cursor(created_at: datetime, row_id: uuid.UUID) -> str:
    raw = json.dumps({"c": created_at.isoformat(), "i": str(row_id)}, separators=(",", ":"))
    return base64.urlsafe_b64encode(raw.encode()).decode().rstrip("=")


def decode_cursor(cursor: str) -> tuple[datetime, uuid.UUID]:
    try:
        padded = cursor + "=" * (-len(cursor) % 4)
        data = json.loads(base64.urlsafe_b64decode(padded.encode()))
        return datetime.fromisoformat(data["c"]), uuid.UUID(data["i"])
    except (ValueError, KeyError, TypeError, binascii.Error) as exc:
        raise AppError(
            ErrorCode.BAD_REQUEST, 400, details=[{"field": "cursor", "issue": "invalid_cursor"}]
        ) from exc


def paginate[*Ts](
    stmt: Select[*Ts],
    created_at: InstrumentedAttribute[datetime],
    row_id: InstrumentedAttribute[uuid.UUID],
    cursor: str | None,
    limit: int,
) -> Select[*Ts]:
    if cursor:
        when, last_id = decode_cursor(cursor)
        stmt = stmt.where(or_(created_at < when, and_(created_at == when, row_id < last_id)))
    return stmt.order_by(created_at.desc(), row_id.desc()).limit(limit + 1)
