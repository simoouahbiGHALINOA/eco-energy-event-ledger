"""Append-only provenance ledger for energy operations events."""

from __future__ import annotations

import hashlib
import json
import math
import re
import sqlite3
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

_GENESIS = "0" * 64
_IDENTIFIER = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
_EVENT_TYPES = {
    "asset_registered",
    "meter_reading",
    "maintenance_performed",
    "inspection_completed",
    "status_changed",
}
_ENERGY_UNITS = {"Wh", "kWh", "MWh", "GWh", "J", "MJ", "GJ"}


def _validate_identifier(value: object, field: str) -> str:
    if not isinstance(value, str) or not _IDENTIFIER.fullmatch(value):
        raise ValueError(f"{field} must be a 1-128 character identifier")
    return value


def _validate_json_value(value: object, field: str = "details", depth: int = 0) -> None:
    if depth > 16:
        raise ValueError(f"{field} exceeds the maximum nesting depth")
    if value is None or isinstance(value, (str, bool, int)):
        return
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError(f"{field} must not contain non-finite numbers")
        return
    if isinstance(value, list):
        for item in value:
            _validate_json_value(item, field, depth + 1)
        return
    if isinstance(value, dict):
        for key, item in value.items():
            if not isinstance(key, str):
                raise TypeError(f"{field} keys must be strings")
            _validate_json_value(item, field, depth + 1)
        return
    raise ValueError(f"{field} must contain only JSON-compatible values")


def _canonical_json(value: object) -> str:
    return json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )


def _utc_timestamp(value: object) -> str:
    if not isinstance(value, str) or len(value) > 40:
        raise ValueError("occurred_at must be an ISO-8601 timestamp with a timezone")
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(
            "occurred_at must be an ISO-8601 timestamp with a timezone"
        ) from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("occurred_at must include a timezone")
    return parsed.astimezone(UTC).isoformat().replace("+00:00", "Z")


@dataclass(frozen=True)
class EnergyEvent:
    """A normalized event with explicit source and source-record provenance."""

    event_id: str
    asset_id: str
    event_type: str
    occurred_at: str
    source: str
    source_record_id: str
    details: dict[str, Any]

    @classmethod
    def from_mapping(cls, value: Mapping[str, object]) -> EnergyEvent:
        if any(not isinstance(key, str) for key in value):
            raise ValueError("event field names must be strings")
        required = {
            "event_id",
            "asset_id",
            "event_type",
            "occurred_at",
            "source",
            "source_record_id",
            "details",
        }
        unknown = set(value) - required
        missing = required - set(value)
        if unknown or missing:
            raise ValueError(
                f"event fields mismatch (missing={sorted(missing)}, "
                f"unknown={sorted(unknown)})"
            )
        event_type = value["event_type"]
        if not isinstance(event_type, str) or event_type not in _EVENT_TYPES:
            raise ValueError(f"event_type must be one of {sorted(_EVENT_TYPES)}")
        source = value["source"]
        if not isinstance(source, str) or not source.strip() or len(source) > 120:
            raise ValueError("source must be a non-empty name of at most 120 characters")
        details = value["details"]
        if not isinstance(details, dict):
            raise TypeError("details must be an object")
        _validate_json_value(details)
        if event_type == "meter_reading":
            reading = details.get("value")
            unit = details.get("unit")
            if (
                isinstance(reading, bool)
                or not isinstance(reading, (int, float))
                or reading < 0
            ):
                raise ValueError("meter_reading details.value must be finite and >= 0")
            try:
                finite_reading = math.isfinite(reading)
            except OverflowError:
                finite_reading = False
            if not finite_reading:
                raise ValueError("meter_reading details.value must be finite and >= 0")
            if not isinstance(unit, str) or unit not in _ENERGY_UNITS:
                raise ValueError(
                    f"meter_reading details.unit must be one of {sorted(_ENERGY_UNITS)}"
                )
        return cls(
            event_id=_validate_identifier(value["event_id"], "event_id"),
            asset_id=_validate_identifier(value["asset_id"], "asset_id"),
            event_type=event_type,
            occurred_at=_utc_timestamp(value["occurred_at"]),
            source=source.strip(),
            source_record_id=_validate_identifier(
                value["source_record_id"], "source_record_id"
            ),
            details=dict(details),
        )

    def as_dict(self) -> dict[str, object]:
        return {
            "event_id": self.event_id,
            "asset_id": self.asset_id,
            "event_type": self.event_type,
            "occurred_at": self.occurred_at,
            "source": self.source,
            "source_record_id": self.source_record_id,
            "details": self.details,
        }


class EnergyEventLedger:
    """Persist energy events as an append-only, verifiable hash chain."""

    def __init__(self, database: str | Path) -> None:
        self._use_uri = str(database) == ":memory:"
        self.database = (
            f"file:energy-ledger-{uuid4().hex}?mode=memory&cache=shared"
            if self._use_uri
            else str(database)
        )
        self._keeper = (
            sqlite3.connect(self.database, uri=True) if self._use_uri else None
        )
        with self._connect() as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS events (
                    sequence INTEGER PRIMARY KEY AUTOINCREMENT,
                    event_id TEXT NOT NULL UNIQUE,
                    payload TEXT NOT NULL,
                    previous_hash TEXT NOT NULL,
                    digest TEXT NOT NULL
                );
                CREATE TRIGGER IF NOT EXISTS events_no_update
                BEFORE UPDATE ON events
                BEGIN
                    SELECT RAISE(ABORT, 'ledger events are immutable');
                END;
                CREATE TRIGGER IF NOT EXISTS events_no_delete
                BEFORE DELETE ON events
                BEGIN
                    SELECT RAISE(ABORT, 'ledger events are immutable');
                END;
                """
            )

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        connection = sqlite3.connect(
            self.database, timeout=10, uri=self._use_uri
        )
        connection.row_factory = sqlite3.Row
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    def close(self) -> None:
        """Release the in-memory database anchor, if one is in use."""
        if self._keeper is not None:
            self._keeper.close()
            self._keeper = None

    def append(self, event: EnergyEvent | Mapping[str, object]) -> dict[str, object]:
        """Validate and append one event; duplicate event IDs are rejected."""
        normalized = EnergyEvent.from_mapping(
            event.as_dict() if isinstance(event, EnergyEvent) else event
        )
        payload = _canonical_json(normalized.as_dict())
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            previous_row = connection.execute(
                "SELECT sequence, digest FROM events ORDER BY sequence DESC LIMIT 1"
            ).fetchone()
            sequence = 1 if previous_row is None else int(previous_row["sequence"]) + 1
            previous_hash = _GENESIS if previous_row is None else previous_row["digest"]
            digest = self._digest(sequence, previous_hash, payload)
            connection.execute(
                "INSERT INTO events(event_id, payload, previous_hash, digest) "
                "VALUES (?, ?, ?, ?)",
                (normalized.event_id, payload, previous_hash, digest),
            )
        return {
            "sequence": sequence,
            "event": normalized.as_dict(),
            "previous_hash": previous_hash,
            "digest": digest,
        }

    @staticmethod
    def _digest(sequence: int, previous_hash: str, payload: str) -> str:
        return hashlib.sha256(
            _canonical_json(
                {
                    "sequence": sequence,
                    "previous_hash": previous_hash,
                    "payload": payload,
                }
            ).encode("utf-8")
        ).hexdigest()

    def events(self, asset_id: str | None = None) -> list[dict[str, object]]:
        """Return ledger records in their committed sequence order."""
        validated_id = (
            None if asset_id is None else _validate_identifier(asset_id, "asset_id")
        )
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT sequence, payload, previous_hash, digest FROM events "
                "ORDER BY sequence"
            ).fetchall()
        if validated_id is not None:
            rows = [
                row
                for row in rows
                if json.loads(row["payload"])["asset_id"] == validated_id
            ]
        return [
            {
                "sequence": row["sequence"],
                "event": json.loads(row["payload"]),
                "previous_hash": row["previous_hash"],
                "digest": row["digest"],
            }
            for row in rows
        ]

    def verify(self) -> bool:
        """Check sequence continuity, payload validity, and every chain digest."""
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT sequence, event_id, payload, previous_hash, digest "
                "FROM events ORDER BY sequence"
            ).fetchall()
        previous_hash = _GENESIS
        expected_sequence = 1
        for row in rows:
            sequence = int(row["sequence"])
            payload = row["payload"]
            if sequence != expected_sequence or row["previous_hash"] != previous_hash:
                return False
            try:
                decoded = json.loads(payload)
                normalized = EnergyEvent.from_mapping(decoded)
                if normalized.event_id != row["event_id"]:
                    return False
                canonical_payload = _canonical_json(normalized.as_dict())
            except (TypeError, ValueError, json.JSONDecodeError):
                return False
            if canonical_payload != payload:
                return False
            digest = self._digest(sequence, previous_hash, payload)
            if digest != row["digest"]:
                return False
            previous_hash = digest
            expected_sequence += 1
        return True


__all__ = ["EnergyEvent", "EnergyEventLedger"]
