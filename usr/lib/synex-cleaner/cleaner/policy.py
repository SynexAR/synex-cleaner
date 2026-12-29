#!/usr/bin/env python3
from __future__ import annotations

import os
from typing import Dict, Any

from cleaner.config import DEFAULT_CONFIG_PATH, load_config, save_config, set_config_value
from cleaner.logger import init_run_context
from cleaner.tasks_system import apply_system_tasks


def apply_policy(
    apt_cache_mode: str,
    journald_days: int,
    journald_maxuse: str,
    coredump_days: int,
    logfiles_days: int,
) -> Dict[str, Any]:
    """
    Root-only:
    - Persist values to /etc/synex-cleaner/synex-cleaner.conf
    - Apply journald retention policy immediately (writes drop-in + restart journald)
    Returns a status dict for GUI.
    """
    if os.geteuid() != 0:
        raise PermissionError("apply_policy requires root")

    cfg = load_config(DEFAULT_CONFIG_PATH)

    set_config_value(cfg, "APT_CACHE_MODE", apt_cache_mode)
    set_config_value(cfg, "JOURNAL_RETENTION_DAYS", str(journald_days))
    set_config_value(cfg, "JOURNAL_MAX_USE", journald_maxuse)
    set_config_value(cfg, "COREDUMP_RETENTION_DAYS", str(coredump_days))
    set_config_value(cfg, "LOGFILES_KEEP_DAYS", str(logfiles_days))

    save_config(cfg, DEFAULT_CONFIG_PATH)

    # Apply journald policy immediately (this is the only one that truly needs "apply now")
    ctx = init_run_context("policy", json_events=False, print_stdout=False)
    rc = apply_system_tasks(
        cfg,
        ctx,
        apt_clean=False,
        apt_autoremove=False,
        apt_purge=False,
        journald_vacuum=False,
        journald_set_retention=True,  # apply now
        coredumps_vacuum=False,
        logfiles_clean=False,
        dry_run=False,
        json_events=False,
    )

    return {
        "ok": rc == 0,
        "apt": {"cache_mode": cfg.apt_cache_mode},
        "journald": {"days": cfg.journal_retention_days, "max_use": cfg.journal_max_use},
        "coredumps": {"days": cfg.coredump_retention_days},
        "logfiles": {"days": cfg.logfiles_keep_days},
    }