#!/usr/bin/env python3
# Synex Cleaner - systemd timer scheduling

from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import Dict, Any, Optional
from cleaner.config import DEFAULT_CONFIG_PATH, load_config, save_config, set_config_value


TIMER_UNIT = "synex-cleaner.timer"
SERVICE_UNIT = "synex-cleaner.service"

OVERRIDE_DIR = Path("/etc/systemd/system/synex-cleaner.timer.d")
OVERRIDE_FILE = OVERRIDE_DIR / "override.conf"

# Calendar strings (local time)
ONCAL_DAILY = "*-*-* 00:00:00"
ONCAL_WEEKLY = "Mon *-*-* 00:00:00"


def _run(cmd: list[str], check: bool = False) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, text=True, capture_output=True, check=check)


def _systemctl(args: list[str], check: bool = False) -> subprocess.CompletedProcess:
    return _run(["systemctl"] + args, check=check)


def requires_root() -> bool:
    return os.geteuid() == 0


def get_status() -> Dict[str, Any]:
    """
    Returns schedule status without requiring root.
    """
    enabled_cp = _systemctl(["is-enabled", TIMER_UNIT], check=False)
    active_cp = _systemctl(["is-active", TIMER_UNIT], check=False)

    enabled = enabled_cp.returncode == 0
    active = active_cp.returncode == 0

    interval = _read_interval_from_override() or "weekly"  # default if none
    return {
        "enabled": enabled,
        "active": active,
        "interval": interval,
        "on_calendar": ONCAL_DAILY if interval == "daily" else ONCAL_WEEKLY,
        "unit": TIMER_UNIT,
    }


def _read_interval_from_override() -> Optional[str]:
    if not OVERRIDE_FILE.exists():
        return None

    txt = OVERRIDE_FILE.read_text(encoding="utf-8", errors="ignore")
    for line in txt.splitlines():
        line = line.strip()
        if line.startswith("OnCalendar="):
            val = line.split("=", 1)[1].strip()
            if val == ONCAL_WEEKLY:
                return "weekly"
            if val == ONCAL_DAILY:
                return "daily"
            # If custom in future, return None or keep a raw value
            return None

    return None


def set_interval(interval: str) -> None:
    """
    Write override.conf with OnCalendar=... and reload systemd.
    Requires root.
    """
    if os.geteuid() != 0:
        raise PermissionError("set_interval requires root")

    if interval not in ("daily", "weekly"):
        raise ValueError("interval must be daily or weekly")

    oncal = ONCAL_DAILY if interval == "daily" else ONCAL_WEEKLY

    OVERRIDE_DIR.mkdir(parents=True, exist_ok=True)
    content = "\n".join(
        [
            "[Timer]",
            f"OnCalendar={oncal}",
            "",
        ]
    )
    OVERRIDE_FILE.write_text(content, encoding="utf-8")

    _systemctl(["daemon-reload"], check=False)


def enable_now() -> None:
    """
    Enable and start the timer.
    Requires root.
    """
    if os.geteuid() != 0:
        raise PermissionError("enable_now requires root")
    _systemctl(["enable", "--now", TIMER_UNIT], check=False)


def disable_now() -> None:
    """
    Disable and stop the timer.
    Requires root.
    """
    if os.geteuid() != 0:
        raise PermissionError("disable_now requires root")
    _systemctl(["disable", "--now", TIMER_UNIT], check=False)

def apply(enabled: bool, interval: str) -> Dict[str, Any]:
    """
    Apply scheduling in one root operation:
    - write timer override for interval
    - enable/disable timer
    - persist to /etc/synex-cleaner/synex-cleaner.conf
    """
    if os.geteuid() != 0:
        raise PermissionError("apply requires root")

    if interval not in ("daily", "weekly"):
        raise ValueError("interval must be daily or weekly")

    # 1) Persist to config file
    cfg = load_config(DEFAULT_CONFIG_PATH)
    set_config_value(cfg, "SCHEDULE_ENABLED", "true" if enabled else "false")
    set_config_value(cfg, "SCHEDULE_INTERVAL", interval)
    save_config(cfg, DEFAULT_CONFIG_PATH)

    # 2) Apply systemd timer
    set_interval(interval)

    if enabled:
        enable_now()
    else:
        disable_now()

    return get_status()