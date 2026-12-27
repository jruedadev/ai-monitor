"""Persistencia local de rollups diarios (ver spec: preserva histórico más
allá de la ventana de retención de cada proveedor). SQLite, stdlib only.
"""
import json
import os
import re
import sqlite3
from datetime import datetime, timedelta, timezone

import accounts
import clients

DB_PATH_DEFAULT = os.path.expanduser("~/.local/share/ai-monitor/history.db")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS daily_project (
    date TEXT NOT NULL, source TEXT NOT NULL, project TEXT NOT NULL,
    tokens INTEGER NOT NULL, cost REAL,
    PRIMARY KEY (date, source, project)
);
CREATE TABLE IF NOT EXISTS daily_model (
    date TEXT NOT NULL, model TEXT NOT NULL,
    tokens INTEGER NOT NULL, cost REAL,
    PRIMARY KEY (date, model)
);
CREATE TABLE IF NOT EXISTS pricing (
    model TEXT PRIMARY KEY,
    input REAL, output REAL, cache_read REAL, cache_write REAL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS roi_settings (
    key TEXT PRIMARY KEY,
    value REAL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS app_settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
"""

ROI_SETTINGS_KEYS = (
    "subscription_cost_claude",
    "subscription_cost_codex",
    "hourly_rate",
    "subscription_start_claude",
    "subscription_start_codex",
)


_PRICING_TIER_COLUMNS = (
    ("long_threshold", "INTEGER"),
    ("input_long", "REAL"),
    ("output_long", "REAL"),
    ("cache_read_long", "REAL"),
    ("cache_write_long", "REAL"),
)


def ensure_schema(db_path):
    os.makedirs(os.path.dirname(db_path), exist_ok=True)
    con = sqlite3.connect(db_path)
    con.executescript(_SCHEMA)
    _migrate_legacy_dates(con)
    _migrate_pricing_tiers(con)
    con.commit()
    con.close()


def _migrate_pricing_tiers(con):
    # Migración aditiva: columnas de tarifa para prompts largos (NULL = sin tramo).
    existing = {row[1] for row in con.execute("PRAGMA table_info(pricing)")}
    for name, sql_type in _PRICING_TIER_COLUMNS:
        if name not in existing:
            con.execute("ALTER TABLE pricing ADD COLUMN %s %s" % (name, sql_type))


def _normalize_date(value):
    return str(value)[:10]


def _migrate_legacy_dates(con):
    for table, group_cols in (
        ("daily_project", ("source", "project")),
        ("daily_model", ("model",)),
    ):
        rows = con.execute(
            f"SELECT date, {', '.join(group_cols)}, tokens, cost FROM {table}"
        ).fetchall()
        if not any(" " in (row[0] or "") for row in rows):
            continue
        cols = len(group_cols)
        chosen = {}
        for row in rows:
            date = row[0]
            key = (date[:10],) + tuple(row[1 : 1 + cols])
            if " " in (date or ""):
                chosen.setdefault(key, (date[:10],) + row[1:])
            else:
                chosen[key] = row
        con.execute(f"DELETE FROM {table}")
        placeholders = ", ".join(["?"] * (cols + 3))
        con.executemany(
            f"INSERT INTO {table} (date, {', '.join(group_cols)}, tokens, cost) "
            f"VALUES ({placeholders})",
            list(chosen.values()),
        )


def record_snapshot(sources, db_path=None):
    if db_path is None:
        db_path = DB_PATH_DEFAULT
    ensure_schema(db_path)

    con = sqlite3.connect(db_path)
    cur = con.cursor()

    source_names = ("claude_code", "codex", "opencode", "hermes", "agy") + tuple(
        k for k in sources if accounts.is_claude_source(k) and k != "claude_code")
    for source_name in source_names:
        for project, v in sources.get(source_name, {}).items():
            for date, day in (v.get("by_day") or {}).items():
                cur.execute(
                    "INSERT OR REPLACE INTO daily_project (date, source, project, tokens, cost) "
                    "VALUES (?, ?, ?, ?, ?)",
                    (_normalize_date(date), source_name, project, day.get("tokens", 0), day.get("cost")),
                )

    orr = sources.get("openrouter") or {}
    if not orr.get("unavailable", True):
        for date, day in (orr.get("by_day") or {}).items():
            cur.execute(
                "INSERT OR REPLACE INTO daily_model (date, model, tokens, cost) VALUES (?, ?, ?, ?)",
                (_normalize_date(date), "__all__", day.get("tokens", 0), day.get("cost")),
            )

    con.commit()
    con.close()


def query_history(days, db_path=None):
    if db_path is None:
        db_path = DB_PATH_DEFAULT
    ensure_schema(db_path)

    cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%d")

    con = sqlite3.connect(db_path)
    con.row_factory = sqlite3.Row
    cur = con.cursor()

    cur.execute(
        "SELECT date, source, project, tokens, cost FROM daily_project "
        "WHERE date >= ? ORDER BY date ASC", (cutoff,)
    )
    daily_project = [dict(r) for r in cur.fetchall()]

    cur.execute(
        "SELECT date, model, tokens, cost FROM daily_model "
        "WHERE date >= ? ORDER BY date ASC", (cutoff,)
    )
    daily_model = [dict(r) for r in cur.fetchall()]

    con.close()
    return {"daily_project": daily_project, "daily_model": daily_model}


def get_roi_settings(db_path=None):
    if db_path is None:
        db_path = DB_PATH_DEFAULT
    ensure_schema(db_path)

    con = sqlite3.connect(db_path)
    rows = dict(con.execute("SELECT key, value FROM roi_settings").fetchall())
    con.close()

    return {key: rows.get(key) for key in ROI_SETTINGS_KEYS}


class RoiSettingsError(ValueError):
    """Payload inválido para /api/roi-settings; server.py lo traduce a HTTP 400."""


_ROI_NUMBER_KEYS = ("subscription_cost_claude", "subscription_cost_codex", "hourly_rate")
_ROI_DATE_KEYS = ("subscription_start_claude", "subscription_start_codex")
_ROI_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def validate_roi_settings(settings):
    """Valida el payload de /api/roi-settings contra el allowlist de ROI_SETTINGS_KEYS.
    No escribe nada; lanza RoiSettingsError con el primer problema encontrado."""
    if not isinstance(settings, dict):
        raise RoiSettingsError("El cuerpo debe ser un objeto JSON")
    for key, value in settings.items():
        if key not in ROI_SETTINGS_KEYS:
            raise RoiSettingsError(f"Clave desconocida: {key}")
        if key in _ROI_NUMBER_KEYS:
            if value is None:
                continue
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise RoiSettingsError(f"{key} debe ser numérico o null")
        elif key in _ROI_DATE_KEYS:
            if value is None:
                continue
            if not isinstance(value, str) or not _ROI_DATE_RE.match(value):
                raise RoiSettingsError(f"{key} debe tener formato YYYY-MM-DD o null")


def save_roi_settings(settings, db_path=None):
    if db_path is None:
        db_path = DB_PATH_DEFAULT
    ensure_schema(db_path)

    now = datetime.now(timezone.utc).isoformat()
    con = sqlite3.connect(db_path)
    for key, value in settings.items():
        if key not in ROI_SETTINGS_KEYS:
            continue
        con.execute(
            "INSERT OR REPLACE INTO roi_settings (key, value, updated_at) VALUES (?, ?, ?)",
            (key, value, now),
        )
    con.commit()
    con.close()


# --- Ajustes de la aplicación (spec 2026-09-29 §3.1) ----------------------------

APP_SETTINGS_WRITABLE = ("client_roots", "accounts")


class AppSettingsError(ValueError):
    """Payload inválido para /api/app-settings; server.py lo traduce a HTTP 400."""


def get_app_settings(db_path=None):
    """Cada clave inválida o corrupta cae a su valor por defecto; nunca lanza por contenido."""
    db_path = db_path or DB_PATH_DEFAULT
    ensure_schema(db_path)
    con = sqlite3.connect(db_path)
    try:
        rows = dict(con.execute("SELECT key, value FROM app_settings").fetchall())
    finally:
        con.close()
    completed = None
    if rows.get("onboarding_completed_at") is not None:
        try:
            value = json.loads(rows["onboarding_completed_at"])
        except ValueError:
            value = None
        completed = value if isinstance(value, str) and value else None
    return {"client_roots": clients.parse_stored_roots(rows.get("client_roots")),
            "accounts": _stored_accounts(rows.get("accounts"), db_path),
            "onboarding_completed_at": completed}


def _stored_accounts(raw, db_path):
    if raw is not None:
        try:
            return accounts.normalize_accounts(json.loads(raw))
        except ValueError:  # JSON corrupto o AccountsError (subclase de ValueError)
            pass
    return accounts.legacy_accounts(get_roi_settings(db_path))


def saved_accounts(db_path=None):
    """Cuentas guardadas explícitamente (None si no hay o son ilegibles). Solo lectura:
    no crea la base ni cae a las cuentas legacy."""
    db_path = db_path or DB_PATH_DEFAULT
    if not os.path.exists(db_path):
        return None
    try:
        con = sqlite3.connect(db_path, timeout=5)
        try:
            row = con.execute("SELECT value FROM app_settings WHERE key = 'accounts'").fetchone()
        finally:
            con.close()
        return accounts.normalize_accounts(json.loads(row[0])) if row else None
    except (sqlite3.Error, ValueError, TypeError):
        return None


def _default_claude(account_list):
    return next((a for a in account_list
                 if a["provider"] == accounts.DEFAULT_PROVIDER and a["default"]), None)


def validate_app_settings(payload, stored=None):
    if not isinstance(payload, dict):
        raise AppSettingsError("El cuerpo debe ser un objeto JSON")
    unknown = sorted(set(payload) - set(APP_SETTINGS_WRITABLE))
    if unknown:
        raise AppSettingsError(f"Clave desconocida: {unknown[0]}")
    if "client_roots" not in payload:
        raise AppSettingsError("Falta client_roots")
    try:
        clean = {"client_roots": clients.normalize_roots(payload["client_roots"])}
    except clients.ClientRootsError as exc:
        raise AppSettingsError(str(exc)) from exc
    if "accounts" in payload:
        try:
            clean["accounts"] = accounts.normalize_accounts(payload["accounts"])
        except accounts.AccountsError as exc:
            raise AppSettingsError(str(exc)) from exc
        old, new = _default_claude(stored or []), _default_claude(clean["accounts"])
        if old and (new["id"] != old["id"] or new["location"] != old["location"]):
            raise AppSettingsError(
                "No se puede cambiar la cuenta por defecto ni su ubicación: reinterpretaría el "
                "histórico ya guardado bajo claude_code")
    return clean


def _put_app_setting(db_path, key, value):
    db_path = db_path or DB_PATH_DEFAULT
    ensure_schema(db_path)
    con = sqlite3.connect(db_path)
    try:
        with con:
            con.execute("INSERT OR REPLACE INTO app_settings (key, value, updated_at) VALUES (?, ?, ?)",
                        (key, json.dumps(value, ensure_ascii=False), datetime.now(timezone.utc).isoformat()))
    finally:
        con.close()


def save_app_settings(settings, db_path=None):
    """Recibe el resultado de validate_app_settings."""
    _put_app_setting(db_path, "client_roots", settings["client_roots"])
    if "accounts" in settings:
        _put_app_setting(db_path, "accounts", settings["accounts"])
        default = _default_claude(settings["accounts"])
        # Mantiene los campos antiguos de ROI alineados con la cuenta por defecto (downgrade seguro).
        save_roi_settings({"subscription_cost_claude": default["monthly_cost"],
                           "subscription_start_claude": default["start_date"]}, db_path)


def complete_onboarding(db_path=None, now=None):
    now = now or datetime.now(timezone.utc).isoformat(timespec="seconds")
    _put_app_setting(db_path, "onboarding_completed_at", now)
    return now
