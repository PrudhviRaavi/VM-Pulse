"""Application settings management with validation, SQLite persistence, and CLI override tracking."""
from __future__ import annotations

import threading
from typing import Any

from core.database import Database

DEFAULT_SETTINGS: dict[str, Any] = {
    "theme": "system",
    "sampling_interval": 2,
    "default_range_minutes": 1,
    "auto_refresh": True,
    "cpu_threshold": 80,
    "ram_threshold": 85,
    "disk_threshold": 90,
    "retention_days": 7,
}

ALLOWED_THEMES = {"system", "light", "dark"}
ALLOWED_RANGES = {1, 5, 15, 30, 60, 360, 1440}


def _is_int(val: Any) -> bool:
    return type(val) is int


def validate_settings_payload(payload: Any, partial: bool = True) -> tuple[dict[str, Any], list[str]]:
    """Validate user-submitted settings and return (cleaned_dict, errors)."""
    if not isinstance(payload, dict):
        return {}, ["Settings payload must be a JSON object."]

    cleaned: dict[str, Any] = {}
    errors: list[str] = []

    def check_key(key: str) -> bool:
        return key in payload

    if check_key("theme"):
        val = payload["theme"]
        if not isinstance(val, str) or val not in ALLOWED_THEMES:
            errors.append("Theme must be one of: system, light, dark.")
        else:
            cleaned["theme"] = val
    elif not partial:
        cleaned["theme"] = DEFAULT_SETTINGS["theme"]

    if check_key("sampling_interval"):
        val = payload["sampling_interval"]
        if not _is_int(val) or not (1 <= val <= 60):
            errors.append("Sampling / refresh interval must be an integer between 1 and 60 seconds.")
        else:
            cleaned["sampling_interval"] = val
    elif not partial:
        cleaned["sampling_interval"] = DEFAULT_SETTINGS["sampling_interval"]

    if check_key("default_range_minutes"):
        val = payload["default_range_minutes"]
        if not _is_int(val) or val not in ALLOWED_RANGES:
            errors.append("Default graph time range must be 1, 5, 15, 30, 60, 360, or 1440 minutes.")
        else:
            cleaned["default_range_minutes"] = val
    elif not partial:
        cleaned["default_range_minutes"] = DEFAULT_SETTINGS["default_range_minutes"]

    if check_key("auto_refresh"):
        val = payload["auto_refresh"]
        if type(val) is not bool:
            errors.append("Auto-refresh must be a boolean.")
        else:
            cleaned["auto_refresh"] = val
    elif not partial:
        cleaned["auto_refresh"] = DEFAULT_SETTINGS["auto_refresh"]

    for thresh_key, label in (
        ("cpu_threshold", "CPU"),
        ("ram_threshold", "RAM"),
        ("disk_threshold", "Disk"),
    ):
        if check_key(thresh_key):
            val = payload[thresh_key]
            if not _is_int(val) or not (1 <= val <= 100):
                errors.append(f"{label} threshold must be an integer between 1 and 100.")
            else:
                cleaned[thresh_key] = val
        elif not partial:
            cleaned[thresh_key] = DEFAULT_SETTINGS[thresh_key]

    if check_key("retention_days"):
        val = payload["retention_days"]
        if not _is_int(val) or not (1 <= val <= 365):
            errors.append("Data retention period must be an integer between 1 and 365 days.")
        else:
            cleaned["retention_days"] = val
    elif not partial:
        cleaned["retention_days"] = DEFAULT_SETTINGS["retention_days"]

    return cleaned, errors


class SettingsManager:
    """Thread-safe settings store backed by SQLite with CLI override precedence."""

    def __init__(self, db: Database, cli_limits: dict[str, int] | None = None):
        self.db = db
        self._lock = threading.Lock()
        self.cli_overrides: dict[str, int] = dict(cli_limits or {})
        self._settings: dict[str, Any] = dict(DEFAULT_SETTINGS)
        self._load_from_db()
        # Apply explicit CLI overrides on startup (CLI takes precedence over persisted DB values)
        for key in ("cpu", "ram", "disk"):
            if key in self.cli_overrides:
                self._settings[f"{key}_threshold"] = int(self.cli_overrides[key])

    def _load_from_db(self) -> None:
        raw = self.db.get_all_settings()
        for key, default_val in DEFAULT_SETTINGS.items():
            if key not in raw:
                continue
            val_str = raw[key]
            try:
                if isinstance(default_val, bool):
                    self._settings[key] = val_str.lower() in ("true", "1", "yes")
                elif isinstance(default_val, int):
                    parsed = int(val_str)
                    cleaned, errs = validate_settings_payload({key: parsed}, partial=True)
                    if not errs and key in cleaned:
                        self._settings[key] = cleaned[key]
                else:
                    cleaned, errs = validate_settings_payload({key: val_str}, partial=True)
                    if not errs and key in cleaned:
                        self._settings[key] = cleaned[key]
            except (ValueError, TypeError):
                continue

    def get_all(self) -> dict[str, Any]:
        with self._lock:
            return dict(self._settings)

    def get_limits(self) -> dict[str, int]:
        with self._lock:
            return {
                "cpu": int(self._settings["cpu_threshold"]),
                "ram": int(self._settings["ram_threshold"]),
                "disk": int(self._settings["disk_threshold"]),
            }

    def update(self, payload: dict[str, Any], now: float | None = None) -> tuple[dict[str, Any], list[str]]:
        cleaned, errors = validate_settings_payload(payload, partial=True)
        if errors:
            return self.get_all(), errors
        if not cleaned:
            return self.get_all(), ["No valid settings fields provided."]
        with self._lock:
            self._settings.update(cleaned)
            # If user explicitly updates a threshold in UI, clear startup CLI override notice for that key
            for k in ("cpu", "ram", "disk"):
                if f"{k}_threshold" in cleaned and k in self.cli_overrides:
                    del self.cli_overrides[k]
            to_save = {k: str(v).lower() if isinstance(v, bool) else str(v) for k, v in cleaned.items()}
            self.db.save_settings(to_save, now=now)
            return dict(self._settings), []

    def reset_defaults(self, now: float | None = None) -> dict[str, Any]:
        with self._lock:
            self._settings = dict(DEFAULT_SETTINGS)
            self.cli_overrides.clear()
            to_save = {
                k: str(v).lower() if isinstance(v, bool) else str(v)
                for k, v in self._settings.items()
            }
            self.db.save_settings(to_save, now=now)
            return dict(self._settings)
