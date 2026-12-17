# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Anderson Dantas Duarte
"""Migrações versionadas do schema SQLite (tabela ``schema_migrations``)."""

from __future__ import annotations

import logging
import time

from canbus_studio.infrastructure.database.connection import Database

log = logging.getLogger(__name__)

MIGRATIONS: list[tuple[int, str, str]] = [
    (
        1,
        "schema inicial v1.0",
        """
        CREATE TABLE IF NOT EXISTS settings (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            key TEXT NOT NULL UNIQUE,
            value TEXT,
            updated_at REAL NOT NULL
        );

        CREATE TABLE IF NOT EXISTS hardware_profiles (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL UNIQUE,
            manufacturer TEXT,
            model TEXT,
            backend TEXT NOT NULL,
            channel TEXT,
            is_fd INTEGER NOT NULL DEFAULT 0,
            bitrate INTEGER,
            data_bitrate INTEGER,
            listen_only INTEGER NOT NULL DEFAULT 0,
            configuration_json TEXT,
            created_at REAL NOT NULL,
            updated_at REAL NOT NULL
        );

        CREATE TABLE IF NOT EXISTS capture_sessions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            session_name TEXT NOT NULL,
            start_time REAL NOT NULL,
            end_time REAL,
            hardware_profile_id INTEGER REFERENCES hardware_profiles(id) ON DELETE SET NULL,
            backend TEXT,
            channel TEXT,
            protocol TEXT,
            bitrate INTEGER,
            data_bitrate INTEGER,
            file_format TEXT,
            file_path TEXT,
            status TEXT NOT NULL DEFAULT 'RECORDING'
                CHECK (status IN ('RECORDING', 'COMPLETE', 'PARTIAL_DROPPED', 'ERROR')),
            messages_received INTEGER NOT NULL DEFAULT 0,
            messages_transmitted INTEGER NOT NULL DEFAULT 0,
            dropped_messages INTEGER NOT NULL DEFAULT 0,
            notes TEXT
        );
        CREATE INDEX IF NOT EXISTS ix_capture_sessions_start ON capture_sessions(start_time);

        CREATE TABLE IF NOT EXISTS transmission_presets (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            group_name TEXT NOT NULL DEFAULT 'Padrão',
            label TEXT NOT NULL,
            can_id INTEGER NOT NULL,
            extended INTEGER NOT NULL DEFAULT 0,
            is_fd INTEGER NOT NULL DEFAULT 0,
            bitrate_switch INTEGER NOT NULL DEFAULT 0,
            dlc INTEGER NOT NULL DEFAULT 0,
            payload_hex TEXT NOT NULL DEFAULT '',
            cycle_ms INTEGER,
            enabled_by_default INTEGER NOT NULL DEFAULT 0,
            dbc_message_name TEXT,
            created_at REAL NOT NULL
        );

        CREATE TABLE IF NOT EXISTS transmission_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            timestamp REAL NOT NULL,
            can_id INTEGER NOT NULL,
            extended INTEGER NOT NULL DEFAULT 0,
            is_fd INTEGER NOT NULL DEFAULT 0,
            bitrate_switch INTEGER NOT NULL DEFAULT 0,
            dlc INTEGER NOT NULL DEFAULT 0,
            payload_hex TEXT NOT NULL DEFAULT '',
            source TEXT NOT NULL CHECK (source IN ('MANUAL', 'CYCLIC', 'DBC', 'REPLAY', 'SCRIPT')),
            result TEXT NOT NULL,
            error_message TEXT
        );
        CREATE INDEX IF NOT EXISTS ix_tx_history_ts ON transmission_history(timestamp);

        CREATE TABLE IF NOT EXISTS dbc_files (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            file_path TEXT NOT NULL UNIQUE,
            alias TEXT,
            bus_channel TEXT,
            enabled INTEGER NOT NULL DEFAULT 1,
            auto_load INTEGER NOT NULL DEFAULT 1,
            checksum_sha256 TEXT,
            added_at REAL NOT NULL
        );

        CREATE TABLE IF NOT EXISTS uds_profiles (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL UNIQUE,
            tx_id INTEGER NOT NULL,
            rx_id INTEGER NOT NULL,
            functional_id INTEGER,
            addressing_mode TEXT NOT NULL DEFAULT 'Normal_11bits',
            is_fd INTEGER NOT NULL DEFAULT 0,
            tx_data_length INTEGER NOT NULL DEFAULT 8,
            padding_byte INTEGER,
            stmin INTEGER NOT NULL DEFAULT 0,
            block_size INTEGER NOT NULL DEFAULT 8,
            p2_timeout_ms INTEGER NOT NULL DEFAULT 1000,
            p2_star_timeout_ms INTEGER NOT NULL DEFAULT 5000,
            security_script_path TEXT,
            created_at REAL NOT NULL,
            updated_at REAL NOT NULL
        );

        CREATE TABLE IF NOT EXISTS uds_did_catalog (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            did_hex TEXT NOT NULL UNIQUE,
            name TEXT NOT NULL,
            codec_type TEXT NOT NULL DEFAULT 'HEX'
                CHECK (codec_type IN ('ASCII','HEX','UINT8','UINT16','UINT32','INT16','INT32','FLOAT')),
            endianness TEXT NOT NULL DEFAULT 'big',
            unit TEXT,
            scale REAL NOT NULL DEFAULT 1.0,
            description TEXT,
            is_builtin INTEGER NOT NULL DEFAULT 0
        );
        """,
    ),
]


def current_version(db: Database) -> int:
    db.executescript(
        "CREATE TABLE IF NOT EXISTS schema_migrations ("
        " version INTEGER PRIMARY KEY, description TEXT, applied_at REAL NOT NULL)"
    )
    return int(db.scalar("SELECT COALESCE(MAX(version), 0) FROM schema_migrations") or 0)


def migrate(db: Database) -> int:
    """Aplica as migrações pendentes; retorna a versão final do schema."""
    version = current_version(db)
    for number, description, script in MIGRATIONS:
        if number <= version:
            continue
        log.info("Aplicando migração %d: %s", number, description)
        db.executescript(script)
        db.execute(
            "INSERT INTO schema_migrations(version, description, applied_at) VALUES (?, ?, ?)",
            (number, description, time.time()),
        )
        version = number
    return version
