#!/usr/bin/env python3
# Synex Cleaner - Config handling (key=value)
# Comments in English by convention.

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Optional


DEFAULT_CONFIG_DIR = Path("/etc/synex-cleaner")
DEFAULT_CONFIG_PATH = DEFAULT_CONFIG_DIR / "synex-cleaner.conf"


@dataclass
class Config:
    # APT
    apt_cache_mode: str = "autoclean"  # autoclean|clean
    apt_autoremove_purge: bool = False

    # Journald
    journal_retention_days: int = 7
    journal_max_use: str = "1G"  # e.g. 500M, 1G, 2G

    # Coredumps
    coredump_retention_days: int = 30

    # Rotated log files
    logfiles_keep_days: int = 30

    # Scheduling (timer)
    schedule_enabled: bool = False
    schedule_interval: str = "weekly"  # daily|weekly (we'll map to OnCalendar in timer)


def _parse_bool(v: str) -> bool:
    v = v.strip().lower()
    return v in ("1", "true", "yes", "y", "on", "enabled")


def _bool_to_str(v: bool) -> str:
    return "true" if v else "false"


def load_config(path: Path = DEFAULT_CONFIG_PATH) -> Config:
    cfg = Config()
    if not path.exists():
        return cfg

    data: Dict[str, str] = {}
    for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if "=" not in line:
            continue
        k, v = line.split("=", 1)
        data[k.strip()] = v.strip()

    # APT
    cfg.apt_cache_mode = data.get("APT_CACHE_MODE", cfg.apt_cache_mode)
    cfg.apt_autoremove_purge = _parse_bool(data.get("APT_AUTOREMOVE_PURGE", _bool_to_str(cfg.apt_autoremove_purge)))

    # Journald
    cfg.journal_retention_days = int(data.get("JOURNAL_RETENTION_DAYS", str(cfg.journal_retention_days)))
    cfg.journal_max_use = data.get("JOURNAL_MAX_USE", cfg.journal_max_use)

    # Coredumps
    cfg.coredump_retention_days = int(data.get("COREDUMP_RETENTION_DAYS", str(cfg.coredump_retention_days)))

    # Logfiles
    cfg.logfiles_keep_days = int(data.get("LOGFILES_KEEP_DAYS", str(cfg.logfiles_keep_days)))

    # Schedule
    cfg.schedule_enabled = _parse_bool(data.get("SCHEDULE_ENABLED", _bool_to_str(cfg.schedule_enabled)))
    cfg.schedule_interval = data.get("SCHEDULE_INTERVAL", cfg.schedule_interval)

    return cfg


def ensure_config_dir() -> None:
    DEFAULT_CONFIG_DIR.mkdir(parents=True, exist_ok=True)


def save_config(cfg: Config, path: Path = DEFAULT_CONFIG_PATH) -> None:
    ensure_config_dir()
    content = [
        "# Synex Cleaner configuration (key=value)",
        "",
        "# APT",
        f"APT_CACHE_MODE={cfg.apt_cache_mode}",
        f"APT_AUTOREMOVE_PURGE={_bool_to_str(cfg.apt_autoremove_purge)}",
        "",
        "# Journald",
        f"JOURNAL_RETENTION_DAYS={cfg.journal_retention_days}",
        f"JOURNAL_MAX_USE={cfg.journal_max_use}",
        "",
        "# Coredumps",
        f"COREDUMP_RETENTION_DAYS={cfg.coredump_retention_days}",
        "",
        "# Rotated log files",
        f"LOGFILES_KEEP_DAYS={cfg.logfiles_keep_days}",
        "",
        "# Scheduling (systemd timer)",
        f"SCHEDULE_ENABLED={_bool_to_str(cfg.schedule_enabled)}",
        f"SCHEDULE_INTERVAL={cfg.schedule_interval}",
        "",
    ]
    path.write_text("\n".join(content), encoding="utf-8")


def config_to_dict(cfg: Config) -> Dict[str, object]:
    return {
        "APT_CACHE_MODE": cfg.apt_cache_mode,
        "APT_AUTOREMOVE_PURGE": cfg.apt_autoremove_purge,
        "JOURNAL_RETENTION_DAYS": cfg.journal_retention_days,
        "JOURNAL_MAX_USE": cfg.journal_max_use,
        "COREDUMP_RETENTION_DAYS": cfg.coredump_retention_days,
        "LOGFILES_KEEP_DAYS": cfg.logfiles_keep_days,
        "SCHEDULE_ENABLED": cfg.schedule_enabled,
        "SCHEDULE_INTERVAL": cfg.schedule_interval,
    }


def set_config_value(cfg: Config, key: str, value: str) -> None:
    k = key.strip().upper()
    v = value.strip()

    if k == "APT_CACHE_MODE":
        if v not in ("autoclean", "clean"):
            raise ValueError("APT_CACHE_MODE must be 'autoclean' or 'clean'")
        cfg.apt_cache_mode = v

    elif k == "APT_AUTOREMOVE_PURGE":
        cfg.apt_autoremove_purge = _parse_bool(v)

    elif k == "JOURNAL_RETENTION_DAYS":
        cfg.journal_retention_days = int(v)

    elif k == "JOURNAL_MAX_USE":
        # We validate lightly; actual journald will accept 'K', 'M', 'G' forms.
        cfg.journal_max_use = v

    elif k == "COREDUMP_RETENTION_DAYS":
        cfg.coredump_retention_days = int(v)

    elif k == "LOGFILES_KEEP_DAYS":
        cfg.logfiles_keep_days = int(v)

    elif k == "SCHEDULE_ENABLED":
        cfg.schedule_enabled = _parse_bool(v)

    elif k == "SCHEDULE_INTERVAL":
        if v not in ("daily", "weekly"):
            raise ValueError("SCHEDULE_INTERVAL must be 'daily' or 'weekly'")
        cfg.schedule_interval = v

    else:
        raise ValueError(f"Unknown config key: {key}")
