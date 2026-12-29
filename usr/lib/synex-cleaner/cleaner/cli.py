#!/usr/bin/env python3
# Synex Cleaner - CLI main

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any, Dict, List
from cleaner import policy as pol

from cleaner.config import (
    DEFAULT_CONFIG_PATH,
    Config,
    config_to_dict,
    load_config,
    save_config,
    set_config_value,
)
from cleaner.logger import init_run_context, info, ok, warn, error
from cleaner.tasks_system import analyze_system_tasks, apply_system_tasks
from cleaner import schedule as sched

VERSION = "0.1.0"


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="synex-cleaner", description="Synex Cleaner (CLI)")
    p.add_argument("--version", action="version", version=f"%(prog)s {VERSION}")

    sub = p.add_subparsers(dest="cmd", required=True)

    # analyze
    pa = sub.add_parser("analyze", help="Analyze space that can be cleaned")
    pa.add_argument("--json", action="store_true", help="Output JSON")

    # run
    pr = sub.add_parser("run", help="Execute selected cleanup tasks")
    pr.add_argument("--json-events", action="store_true", help="Output JSON event stream (one JSON per line)")
    pr.add_argument("--dry-run", action="store_true", help="Simulate without making changes")
    pr.add_argument("--yes", action="store_true", help="Non-interactive (reserved for future prompts)")

    # System task flags (stage 1)
    pr.add_argument("--apt-clean", action="store_true", help="Clean APT cache (autoclean/clean by config)")
    pr.add_argument("--apt-autoremove", action="store_true", help="Run apt autoremove")
    pr.add_argument("--apt-purge", action="store_true", help="Use --purge with autoremove")

    pr.add_argument("--journald-vacuum", action="store_true", help="Vacuum journald by time and size (config)")
    pr.add_argument("--journald-set-retention", action="store_true", help="Write journald retention policy drop-in")

    pr.add_argument("--coredumps-vacuum", action="store_true", help="Vacuum coredumps (config)")
    pr.add_argument("--logfiles-clean", action="store_true", help="Delete rotated log files older than policy")

    pr.add_argument("--all", action="store_true", help="Run all System tasks with safe defaults")

    # config
    pc = sub.add_parser("config", help="Show or set configuration")
    g = pc.add_mutually_exclusive_group(required=True)
    g.add_argument("--show", action="store_true", help="Show current config")
    g.add_argument("--set", nargs=2, metavar=("KEY", "VALUE"), help="Set config value")

    # schedule
    ps = sub.add_parser("schedule", help="Manage systemd timer scheduling")
    ps.add_argument("--json", action="store_true", help="Output JSON")
    ps.add_argument("--status", action="store_true", help="Show current schedule status")
    ps.add_argument("--enable", action="store_true", help="Enable and start the timer")
    ps.add_argument("--disable", action="store_true", help="Disable and stop the timer")
    ps.add_argument("--interval", choices=["daily", "weekly"], help="Set timer interval (daily/weekly)")
    ps.add_argument("--apply", action="store_true", help="Apply enabled/interval in one operation")
    ps.add_argument("--enabled", choices=["true", "false"], help="Enable or disable schedule (used with --apply)")

    # policy
    pp = sub.add_parser("policy", help="Manage system policy (journald/coredumps/logfiles)")
    pp.add_argument("--json", action="store_true", help="Output JSON")
    pp.add_argument("--show", action="store_true", help="Show current policy (from config)")
    pp.add_argument("--apply", action="store_true", help="Apply policy (writes config + applies journald policy now)")

    pp.add_argument("--journald-days", type=int, default=None, help="Journald retention days")
    pp.add_argument("--journald-maxuse", default=None, help="Journald SystemMaxUse (e.g. 500M, 1G)")
    pp.add_argument("--coredump-days", type=int, default=None, help="Coredump retention days")
    pp.add_argument("--logfiles-days", type=int, default=None, help="Rotated log files keep days")
    pp.add_argument("--apt-cache-mode", choices=["autoclean", "clean"], default=None, help="APT cache cleanup mode")

    return p


def main() -> int:
    args = _build_parser().parse_args()
    cfg = load_config(DEFAULT_CONFIG_PATH)

    if args.cmd == "analyze":
        data = {
            "version": VERSION,
            "timestamp": _utc_now(),
            "tasks": [],
            "config": {
                "system": {
                    "APT_CACHE_MODE": cfg.apt_cache_mode,
                    "JOURNAL_RETENTION_DAYS": cfg.journal_retention_days,
                    "JOURNAL_MAX_USE": cfg.journal_max_use,
                    "LOGFILES_KEEP_DAYS": cfg.logfiles_keep_days,
                }
            },
        }

        data["tasks"].extend(analyze_system_tasks(cfg))

        if args.json:
            print(json.dumps(data, indent=2))
        else:
            # Human summary (English only, per your decision)
            print(f"Synex Cleaner {VERSION}")
            print(f"Timestamp: {data['timestamp']}")
            total = sum(int(t.get("size_bytes", 0)) for t in data["tasks"])
            print(f"Total estimated bytes: {total}")
            for t in data["tasks"]:
                print(f"- {t['id']}: {t.get('size_bytes', 0)} bytes")
        return 0

    if args.cmd == "config":
        if args.show:
            for k, v in config_to_dict(cfg).items():
                print(f"{k}={v}")
            return 0

        if args.set:
            key, value = args.set
            try:
                set_config_value(cfg, key, value)
                save_config(cfg, DEFAULT_CONFIG_PATH)
                print("OK")
                return 0
            except Exception as e:
                print(f"ERROR: {e}", file=sys.stderr)
                return 2

    if args.cmd == "schedule":
        # Default action: status
        if not any([args.status, args.enable, args.disable, args.interval, args.apply]):
            args.status = True

        # APPLY (one-shot root operation to avoid multiple pkexec prompts)
        if args.apply:
            if os.geteuid() != 0:
                print("ERROR: schedule apply requires root (use pkexec or sudo)", file=sys.stderr)
                return 1
            if args.enabled is None or args.interval is None:
                print("ERROR: --apply requires --enabled true|false and --interval daily|weekly", file=sys.stderr)
                return 2

            enabled_bool = (args.enabled == "true")
            st = sched.apply(enabled_bool, args.interval)

            if args.json:
                print(json.dumps(st, indent=2))
            else:
                print("OK")
            return 0

        # STATUS (no root required)
        if args.status:
            st = sched.get_status()
            if args.json:
                print(json.dumps(st, indent=2))
            else:
                print(f"enabled={st['enabled']}")
                print(f"active={st['active']}")
                print(f"interval={st['interval']}")
                print(f"on_calendar={st['on_calendar']}")
            return 0

        # From here, we apply changes => root required
        if os.geteuid() != 0:
            print("ERROR: schedule changes require root (use pkexec or sudo)", file=sys.stderr)
            return 1

        # If interval is provided, write override first
        if args.interval:
            sched.set_interval(args.interval)

        # Enable/disable
        if args.enable:
            sched.enable_now()
        if args.disable:
            sched.disable_now()

        # Return updated status as confirmation
        st = sched.get_status()
        if args.json:
            print(json.dumps(st, indent=2))
        else:
            print("OK")
        return 0

    if args.cmd == "policy":
        cfg = load_config(DEFAULT_CONFIG_PATH)

        # Default action
        if not any([args.show, args.apply]):
            args.show = True

        if args.show:
            data = {
                "apt_cache_mode": cfg.apt_cache_mode,
                "journald_days": cfg.journal_retention_days,
                "journald_maxuse": cfg.journal_max_use,
                "coredump_days": cfg.coredump_retention_days,
                "logfiles_days": cfg.logfiles_keep_days,
            }
            if args.json:
                print(json.dumps(data, indent=2))
            else:
                for k, v in data.items():
                    print(f"{k}={v}")
            return 0

        if args.apply:
            if os.geteuid() != 0:
                print("ERROR: policy apply requires root (use pkexec or sudo)", file=sys.stderr)
                return 1

            # Use provided values or config defaults
            journald_days = args.journald_days if args.journald_days is not None else cfg.journal_retention_days
            journald_maxuse = args.journald_maxuse if args.journald_maxuse is not None else cfg.journal_max_use
            coredump_days = args.coredump_days if args.coredump_days is not None else cfg.coredump_retention_days
            logfiles_days = args.logfiles_days if args.logfiles_days is not None else cfg.logfiles_keep_days
            apt_cache_mode = args.apt_cache_mode if args.apt_cache_mode is not None else cfg.apt_cache_mode

            st = pol.apply_policy(apt_cache_mode, journald_days, journald_maxuse, coredump_days, logfiles_days)
            if args.json:
                print(json.dumps(st, indent=2))
            else:
                print("OK" if st.get("ok") else "ERROR")
            return 0

    if args.cmd == "run":
        ctx = init_run_context("run", json_events=args.json_events)

        # If --all: run all system tasks
        apt_clean = args.apt_clean
        apt_autoremove = args.apt_autoremove
        apt_purge = args.apt_purge
        journald_vacuum = args.journald_vacuum
        journald_set_retention = args.journald_set_retention
        coredumps_vacuum = args.coredumps_vacuum
        logfiles_clean = args.logfiles_clean

        if args.all:
            apt_clean = True
            apt_autoremove = True
            apt_purge = False  # safe default; user can enable explicitly
            journald_set_retention = True
            journald_vacuum = True
            coredumps_vacuum = True
            logfiles_clean = True

        # Nothing selected
        if not any([apt_clean, apt_autoremove, apt_purge, journald_vacuum, journald_set_retention, coredumps_vacuum, logfiles_clean]):
            error(ctx, "No tasks selected. Use flags like --all, --apt-clean, --journald-vacuum, etc.")
            return 2

        # Root required for system tasks
        if os.geteuid() != 0:
            error(ctx, "This run includes system tasks and requires root. Use pkexec or sudo.")
            return 1

        rc = apply_system_tasks(
            cfg,
            ctx,
            apt_clean=apt_clean,
            apt_autoremove=apt_autoremove,
            apt_purge=apt_purge,
            journald_vacuum=journald_vacuum,
            journald_set_retention=journald_set_retention,
            coredumps_vacuum=coredumps_vacuum,
            logfiles_clean=logfiles_clean,
            dry_run=args.dry_run,
            json_events=args.json_events,
        )

        if rc == 0:
            ok(ctx, "Completed successfully", task_id="run")
        else:
            error(ctx, "Completed with errors", task_id="run")
        return rc

    return 0


def _utc_now() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
