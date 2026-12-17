# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Anderson Dantas Duarte
"""Repositórios SQLite: Settings, HardwareProfiles, Sessions, TxPresets, TxHistory, DBC e UDS.

Os repositórios trabalham com ``dict`` (linhas) para não acoplar a infraestrutura aos
modelos das camadas superiores; os serviços fazem a conversão para modelos tipados.
"""

from __future__ import annotations

import json
import time
from typing import Any

from canbus_studio.infrastructure.database.connection import Database


class TableRepository:
    table: str = ""
    columns: tuple[str, ...] = ()
    order_by: str = "id"
    timestamps: tuple[str, ...] = ()  # colunas preenchidas automaticamente com time.time()

    def __init__(self, db: Database) -> None:
        self.db = db

    def _clean(self, data: dict[str, Any]) -> dict[str, Any]:
        return {k: v for k, v in data.items() if k in self.columns}

    def list(self, where: str = "", params: tuple = ()) -> list[dict[str, Any]]:
        sql = f"SELECT * FROM {self.table}"
        if where:
            sql += f" WHERE {where}"
        return self.db.query(f"{sql} ORDER BY {self.order_by}", params)

    def get(self, row_id: int) -> dict[str, Any] | None:
        return self.db.query_one(f"SELECT * FROM {self.table} WHERE id = ?", (row_id,))

    def insert(self, data: dict[str, Any]) -> int:
        row = self._clean(data)
        now = time.time()
        for col in self.timestamps:
            row.setdefault(col, now)
        cols = ", ".join(row)
        marks = ", ".join("?" for _ in row)
        return self.db.execute(f"INSERT INTO {self.table} ({cols}) VALUES ({marks})", tuple(row.values()))

    def update(self, row_id: int, data: dict[str, Any]) -> None:
        row = self._clean(data)
        row.pop("id", None)
        if "updated_at" in self.columns:
            row["updated_at"] = time.time()
        if not row:
            return
        sets = ", ".join(f"{k} = ?" for k in row)
        self.db.execute(f"UPDATE {self.table} SET {sets} WHERE id = ?", (*row.values(), row_id))

    def delete(self, row_id: int) -> None:
        self.db.execute(f"DELETE FROM {self.table} WHERE id = ?", (row_id,))

    def count(self) -> int:
        return int(self.db.scalar(f"SELECT COUNT(*) FROM {self.table}") or 0)


class SettingsRepository:
    """Chave/valor com serialização JSON."""

    def __init__(self, db: Database) -> None:
        self.db = db

    def get(self, key: str, default: Any = None) -> Any:
        row = self.db.query_one("SELECT value FROM settings WHERE key = ?", (key,))
        if row is None or row["value"] is None:
            return default
        try:
            return json.loads(row["value"])
        except json.JSONDecodeError:
            return row["value"]

    def set(self, key: str, value: Any) -> None:
        self.db.execute(
            "INSERT INTO settings(key, value, updated_at) VALUES (?, ?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at",
            (key, json.dumps(value, ensure_ascii=False), time.time()),
        )

    def delete(self, key: str) -> None:
        self.db.execute("DELETE FROM settings WHERE key = ?", (key,))

    def all(self) -> dict[str, Any]:
        out = {}
        for row in self.db.query("SELECT key, value FROM settings"):
            try:
                out[row["key"]] = json.loads(row["value"])
            except (TypeError, json.JSONDecodeError):
                out[row["key"]] = row["value"]
        return out


class HardwareProfileRepository(TableRepository):
    table = "hardware_profiles"
    columns = ("id", "name", "manufacturer", "model", "backend", "channel", "is_fd", "bitrate",
               "data_bitrate", "listen_only", "configuration_json", "created_at", "updated_at")
    order_by = "name COLLATE NOCASE"
    timestamps = ("created_at", "updated_at")

    def get_by_name(self, name: str) -> dict[str, Any] | None:
        return self.db.query_one("SELECT * FROM hardware_profiles WHERE name = ?", (name,))

    def duplicate(self, row_id: int) -> int:
        src = self.get(row_id)
        if src is None:
            raise KeyError(row_id)
        base = f"{src['name']} (cópia)"
        name, n = base, 2
        while self.get_by_name(name):
            name, n = f"{base} {n}", n + 1
        src.pop("id")
        src.pop("created_at")
        src.pop("updated_at")
        src["name"] = name
        return self.insert(src)


class CaptureSessionRepository(TableRepository):
    table = "capture_sessions"
    columns = ("id", "session_name", "start_time", "end_time", "hardware_profile_id", "backend",
               "channel", "protocol", "bitrate", "data_bitrate", "file_format", "file_path", "status",
               "messages_received", "messages_transmitted", "dropped_messages", "notes")
    order_by = "start_time DESC"

    def mark_stale_recordings(self) -> int:
        """Sessões que ficaram em RECORDING (encerramento abrupto) viram ERROR."""
        return self.db.execute(
            "UPDATE capture_sessions SET status = 'ERROR', notes = COALESCE(notes, '') || "
            "' [encerramento inesperado]' WHERE status = 'RECORDING'"
        )


class TxPresetRepository(TableRepository):
    table = "transmission_presets"
    columns = ("id", "group_name", "label", "can_id", "extended", "is_fd", "bitrate_switch", "dlc",
               "payload_hex", "cycle_ms", "enabled_by_default", "dbc_message_name", "created_at")
    order_by = "group_name, label"
    timestamps = ("created_at",)

    def groups(self) -> list[str]:
        return [r["group_name"] for r in self.db.query(
            "SELECT DISTINCT group_name FROM transmission_presets ORDER BY group_name")]

    def delete_group(self, group: str) -> None:
        self.db.execute("DELETE FROM transmission_presets WHERE group_name = ?", (group,))


class TxHistoryRepository(TableRepository):
    table = "transmission_history"
    columns = ("id", "timestamp", "can_id", "extended", "is_fd", "bitrate_switch", "dlc",
               "payload_hex", "source", "result", "error_message")
    order_by = "timestamp DESC"
    MAX_ROWS = 50_000

    def add_many(self, rows: list[dict[str, Any]]) -> None:
        if not rows:
            return
        cols = [c for c in self.columns if c != "id"]
        defaults = {"extended": 0, "is_fd": 0, "bitrate_switch": 0, "dlc": 0, "payload_hex": ""}
        self.db.executemany(
            f"INSERT INTO transmission_history ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})",
            [tuple(r.get(c, defaults.get(c)) for c in cols) for r in rows],
        )

    def recent(self, limit: int = 500) -> list[dict[str, Any]]:
        return self.db.query("SELECT * FROM transmission_history ORDER BY id DESC LIMIT ?", (limit,))

    def trim(self) -> None:
        self.db.execute(
            "DELETE FROM transmission_history WHERE id <= "
            "(SELECT id FROM transmission_history ORDER BY id DESC LIMIT 1 OFFSET ?)",
            (self.MAX_ROWS,),
        )

    def clear(self) -> None:
        self.db.execute("DELETE FROM transmission_history")


class DbcFileRepository(TableRepository):
    table = "dbc_files"
    columns = ("id", "file_path", "alias", "bus_channel", "enabled", "auto_load", "checksum_sha256",
               "added_at")
    order_by = "added_at"
    timestamps = ("added_at",)

    def upsert(self, data: dict[str, Any]) -> int:
        existing = self.db.query_one("SELECT id FROM dbc_files WHERE file_path = ?", (data["file_path"],))
        if existing:
            self.update(existing["id"], data)
            return existing["id"]
        return self.insert(data)

    def remove_path(self, path: str) -> None:
        self.db.execute("DELETE FROM dbc_files WHERE file_path = ?", (path,))


class UdsProfileRepository(TableRepository):
    table = "uds_profiles"
    columns = ("id", "name", "tx_id", "rx_id", "functional_id", "addressing_mode", "is_fd",
               "tx_data_length", "padding_byte", "stmin", "block_size", "p2_timeout_ms",
               "p2_star_timeout_ms", "security_script_path", "created_at", "updated_at")
    order_by = "name COLLATE NOCASE"
    timestamps = ("created_at", "updated_at")

    def get_by_name(self, name: str) -> dict[str, Any] | None:
        return self.db.query_one("SELECT * FROM uds_profiles WHERE name = ?", (name,))


class DidCatalogRepository(TableRepository):
    table = "uds_did_catalog"
    columns = ("id", "did_hex", "name", "codec_type", "endianness", "unit", "scale", "description",
               "is_builtin")
    order_by = "did_hex"

    def upsert(self, data: dict[str, Any]) -> int:
        existing = self.db.query_one("SELECT id FROM uds_did_catalog WHERE did_hex = ?", (data["did_hex"],))
        if existing:
            self.update(existing["id"], data)
            return existing["id"]
        return self.insert(data)


class Repositories:
    """Agrupa todos os repositórios sobre a mesma conexão."""

    def __init__(self, db: Database) -> None:
        self.db = db
        self.settings = SettingsRepository(db)
        self.hardware_profiles = HardwareProfileRepository(db)
        self.sessions = CaptureSessionRepository(db)
        self.tx_presets = TxPresetRepository(db)
        self.tx_history = TxHistoryRepository(db)
        self.dbc_files = DbcFileRepository(db)
        self.uds_profiles = UdsProfileRepository(db)
        self.did_catalog = DidCatalogRepository(db)
