#!/usr/bin/env python3
# Synex Cleaner - System tasks (Stage 1)

from __future__ import annotations

import os
import re
import subprocess
from datetime import datetime, timedelta
from pathlib import Path
from typing import Dict, List, Optional

from cleaner.config import Config
from cleaner.logger import RunContext, info, warn, ok, error


def _run_cmd(cmd: List[str], check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, text=True, capture_output=True, check=check)


def _du_bytes(path: Path) -> int:
    if not path.exists():
        return 0
    try:
        # GNU du -sb is available on Debian
        cp = _run_cmd(["du", "-sb", str(path)], check=False)
        if cp.returncode != 0:
            return 0
        return int(cp.stdout.strip().split()[0])
    except Exception:
        return 0


_SIZE_RE = re.compile(r"([0-9]+(?:\.[0-9]+)?)\s*([KMGTP]?)(?:B)?", re.IGNORECASE)


def _parse_human_size_to_bytes(s: str) -> Optional[int]:
    """
    Parse sizes like: 10K, 200M, 1.5G, 1234B
    Uses base 1024.
    """
    s = s.strip()
    m = _SIZE_RE.search(s)
    if not m:
        return None
    num = float(m.group(1))
    unit = m.group(2).upper() if m.group(2) else ""
    mult = 1
    if unit == "K":
        mult = 1024
    elif unit == "M":
        mult = 1024**2
    elif unit == "G":
        mult = 1024**3
    elif unit == "T":
        mult = 1024**4
    elif unit == "P":
        mult = 1024**5
    return int(num * mult)


def analyze_system_tasks(cfg: Config) -> List[Dict[str, object]]:
    tasks: List[Dict[str, object]] = []

    # APT cache
    apt_cache_dir = Path("/var/cache/apt/archives")
    tasks.append(
        {
            "id": "apt_cache",
            "scope": "system",
            "requires_root": True,
            "size_bytes": _du_bytes(apt_cache_dir),
            "details": {
                "paths": [str(apt_cache_dir)],
                "commands": ["apt-get autoclean", "apt-get clean"],
            },
        }
    )

    # Journald disk usage
    j_bytes = _journald_disk_usage_bytes()
    tasks.append(
        {
            "id": "journald",
            "scope": "system",
            "requires_root": True,
            "size_bytes": j_bytes if j_bytes is not None else 0,
            "details": {
                "commands": ["journalctl --disk-usage", "journalctl --vacuum-time=Nd", "journalctl --vacuum-size=X"],
                "policy": {
                    "JOURNAL_RETENTION_DAYS": cfg.journal_retention_days,
                    "JOURNAL_MAX_USE": cfg.journal_max_use,
                },
            },
        }
    )

    # Coredumps (file-based): /var/lib/systemd/coredump
    coredump_dir = Path("/var/lib/systemd/coredump")
    tasks.append(
        {
            "id": "coredumps",
            "scope": "system",
            "requires_root": True,
            "size_bytes": _du_bytes(coredump_dir),
            "details": {
                "paths": [str(coredump_dir)],
                "policy": {"COREDUMP_RETENTION_DAYS": cfg.coredump_retention_days},
            },
        }
    )

    # Rotated logs (by age)
    files = _find_rotated_logs(cfg.logfiles_keep_days)
    total = sum(f.stat().st_size for f in files if f.exists())
    tasks.append(
        {
            "id": "logfiles_rotated",
            "scope": "system",
            "requires_root": True,
            "size_bytes": total,
            "details": {
                "paths": ["/var/log", "/var/log/apt"],
                "keep_days": cfg.logfiles_keep_days,
                "files_count": len(files),
            },
        }
    )

    return tasks


def _journald_disk_usage_bytes() -> Optional[int]:
    try:
        cp = _run_cmd(["journalctl", "--disk-usage", "--no-pager"], check=False)
        if cp.returncode != 0:
            return None
        # Typical output: "Archived and active journals take up 1.2G in the file system."
        text = cp.stdout.strip()
        m = re.search(r"take up\s+([0-9.]+\s*[KMGTP]?B?)", text, re.IGNORECASE)
        if not m:
            return None
        return _parse_human_size_to_bytes(m.group(1))
    except Exception:
        return None


def _find_old_coredump_files(retention_days: int) -> List[Path]:
    """
    Return coredump files older than retention_days from /var/lib/systemd/coredump.
    File-based cleanup avoids version-specific coredumpctl behaviors.
    """
    coredump_dir = Path("/var/lib/systemd/coredump")
    if not coredump_dir.exists():
        return []

    cutoff = datetime.now() - timedelta(days=retention_days)
    targets: List[Path] = []

    for p in coredump_dir.iterdir():
        if not p.is_file():
            continue
        try:
            mtime = datetime.fromtimestamp(p.stat().st_mtime)
        except Exception:
            continue
        if mtime < cutoff:
            targets.append(p)

    return targets


def _find_rotated_logs(keep_days: int) -> List[Path]:
    """
    Find rotated logs older than keep_days in /var/log and /var/log/apt.
    We only target rotated forms: *.gz, *.1, *.2, etc.
    Also dpkg.log.* (but NOT dpkg.log).
    """
    targets: List[Path] = []
    cutoff = datetime.now() - timedelta(days=keep_days)

    # Common log bases in Debian systems
    roots = [Path("/var/log"), Path("/var/log/apt")]
    patterns = [
        re.compile(r".*\.gz$"),
        re.compile(r".*\.[0-9]+$"),
        re.compile(r"^dpkg\.log\..+"),
        re.compile(r"^history\.log\..+"),
        re.compile(r"^term\.log\..+"),
    ]

    for root in roots:
        if not root.exists():
            continue
        try:
            for p in root.rglob("*"):
                if not p.is_file():
                    continue
                name = p.name

                # Skip active (non-rotated) logs explicitly
                if name in ("syslog", "auth.log", "daemon.log", "kern.log", "dpkg.log", "history.log", "term.log"):
                    continue

                matched = any(rx.match(name) for rx in patterns)
                if not matched:
                    continue

                try:
                    mtime = datetime.fromtimestamp(p.stat().st_mtime)
                except Exception:
                    continue

                # Only if older than keep_days
                if mtime < cutoff:
                    targets.append(p)
        except Exception:
            continue

    return targets


def apply_system_tasks(
    cfg: Config,
    ctx: RunContext,
    *,
    apt_clean: bool,
    apt_autoremove: bool,
    apt_purge: bool,
    journald_vacuum: bool,
    journald_set_retention: bool,
    coredumps_vacuum: bool,
    logfiles_clean: bool,
    dry_run: bool,
    json_events: bool,
) -> int:
    """
    Returns 0 on success, non-zero on failures.
    """
    if os.geteuid() != 0 and (apt_clean or apt_autoremove or apt_purge or journald_vacuum or journald_set_retention or coredumps_vacuum or logfiles_clean):
        error(ctx, "This action requires root. Please run with pkexec or sudo.")
        return 1

    rc = 0

    if apt_clean:
        rc |= _task_apt_clean(cfg, ctx, dry_run=dry_run)

    if apt_autoremove:
        rc |= _task_apt_autoremove(cfg, ctx, purge=apt_purge or cfg.apt_autoremove_purge, dry_run=dry_run)

    if journald_set_retention:
        rc |= _task_journald_set_retention(cfg, ctx, dry_run=dry_run)

    if journald_vacuum:
        rc |= _task_journald_vacuum(cfg, ctx, dry_run=dry_run)

    if coredumps_vacuum:
        rc |= _task_coredumps_vacuum(cfg, ctx, dry_run=dry_run)

    if logfiles_clean:
        rc |= _task_logfiles_clean(cfg, ctx, dry_run=dry_run)

    return rc


def _task_apt_clean(cfg: Config, ctx: RunContext, *, dry_run: bool) -> int:
    task_id = "apt_clean"
    mode = cfg.apt_cache_mode
    info(ctx, f"APT cache cleanup (mode={mode})", task_id=task_id)
    cmd = ["apt-get", "autoclean"] if mode == "autoclean" else ["apt-get", "clean"]
    if dry_run:
        warn(ctx, f"DRY-RUN: would run: {' '.join(cmd)}", task_id=task_id)
        return 0
    return _run_logged(ctx, cmd, task_id=task_id)


def _task_apt_autoremove(cfg: Config, ctx: RunContext, *, purge: bool, dry_run: bool) -> int:
    task_id = "apt_autoremove"
    info(ctx, f"APT autoremove (purge={purge})", task_id=task_id)
    cmd = ["apt-get", "-y", "autoremove"]
    if purge:
        cmd.append("--purge")
    if dry_run:
        warn(ctx, f"DRY-RUN: would run: {' '.join(cmd)}", task_id=task_id)
        return 0
    return _run_logged(ctx, cmd, task_id=task_id)


def _task_journald_set_retention(cfg: Config, ctx: RunContext, *, dry_run: bool) -> int:
    task_id = "journald_set"
    info(ctx, "Configuring systemd-journald retention policy (time + size)", task_id=task_id)

    dropin_dir = Path("/etc/systemd/journald.conf.d")
    dropin_file = dropin_dir / "synex-cleaner.conf"

    max_ret_sec = int(cfg.journal_retention_days) * 24 * 60 * 60
    max_use = cfg.journal_max_use

    content = "\n".join(
        [
            "# Managed by Synex Cleaner",
            "[Journal]",
            f"MaxRetentionSec={max_ret_sec}",
            f"SystemMaxUse={max_use}",
            "",
        ]
    )

    if dry_run:
        warn(ctx, f"DRY-RUN: would write {dropin_file} with:", task_id=task_id)
        for line in content.splitlines():
            warn(ctx, f"  {line}", task_id=task_id)
        warn(ctx, "DRY-RUN: would restart systemd-journald", task_id=task_id)
        return 0

    try:
        dropin_dir.mkdir(parents=True, exist_ok=True)
        dropin_file.write_text(content, encoding="utf-8")
    except Exception as e:
        error(ctx, f"Failed to write journald drop-in: {e}", task_id=task_id)
        return 1

    # Restart journald to apply immediately
    return _run_logged(ctx, ["systemctl", "restart", "systemd-journald"], task_id=task_id)


def _task_journald_vacuum(cfg: Config, ctx: RunContext, *, dry_run: bool) -> int:
    task_id = "journald_vacuum"
    info(ctx, f"Vacuuming journald (time={cfg.journal_retention_days}d, size={cfg.journal_max_use})", task_id=task_id)

    cmds = [
        ["journalctl", f"--vacuum-time={cfg.journal_retention_days}d"],
        ["journalctl", f"--vacuum-size={cfg.journal_max_use}"],
    ]

    for cmd in cmds:
        if dry_run:
            warn(ctx, f"DRY-RUN: would run: {' '.join(cmd)}", task_id=task_id)
            continue
        if _run_logged(ctx, cmd, task_id=task_id) != 0:
            return 1
    return 0


def _task_coredumps_vacuum(cfg: Config, ctx: RunContext, *, dry_run: bool) -> int:
    task_id = "coredumps"
    coredump_dir = Path("/var/lib/systemd/coredump")
    info(ctx, f"Cleaning coredumps older than {cfg.coredump_retention_days} days ({coredump_dir})", task_id=task_id)

    files = _find_old_coredump_files(cfg.coredump_retention_days)
    info(ctx, f"Coredumps to delete: {len(files)}", task_id=task_id)

    if dry_run:
        for f in files[:50]:
            warn(ctx, f"DRY-RUN: would delete: {f}", task_id=task_id)
        if len(files) > 50:
            warn(ctx, f"DRY-RUN: ... plus {len(files) - 50} more files", task_id=task_id)
        return 0

    failures = 0
    for f in files:
        try:
            f.unlink(missing_ok=True)
        except Exception:
            failures += 1

    if failures:
        warn(ctx, f"Failed to delete {failures} coredump file(s)", task_id=task_id)
        return 1

    ok(ctx, "Coredumps cleaned", task_id=task_id)
    return 0


def _task_logfiles_clean(cfg: Config, ctx: RunContext, *, dry_run: bool) -> int:
    task_id = "logfiles_clean"
    files = _find_rotated_logs(cfg.logfiles_keep_days)
    info(ctx, f"Cleaning rotated log files older than {cfg.logfiles_keep_days} days (count={len(files)})", task_id=task_id)

    if dry_run:
        for f in files[:50]:
            warn(ctx, f"DRY-RUN: would delete: {f}", task_id=task_id)
        if len(files) > 50:
            warn(ctx, f"DRY-RUN: ... plus {len(files) - 50} more files", task_id=task_id)
        return 0

    failures = 0
    for f in files:
        try:
            f.unlink(missing_ok=True)
        except Exception:
            failures += 1

    if failures:
        warn(ctx, f"Failed to delete {failures} file(s)", task_id=task_id)
        return 1

    ok(ctx, "Rotated log files cleaned", task_id=task_id)
    return 0


def _run_logged(ctx: RunContext, cmd: List[str], check: bool = True, task_id: str = "") -> int:
    info(ctx, f"Running: {' '.join(cmd)}", task_id=task_id)
    try:
        cp = subprocess.run(cmd, text=True, capture_output=True, check=False)
        if cp.stdout:
            for line in cp.stdout.splitlines():
                info(ctx, line, task_id=task_id)
        if cp.stderr:
            for line in cp.stderr.splitlines():
                warn(ctx, line, task_id=task_id)

        if check and cp.returncode != 0:
            error(ctx, f"Command failed with exit code {cp.returncode}", task_id=task_id)
            return 1
        return 0
    except Exception as e:
        error(ctx, f"Failed to run command: {e}", task_id=task_id)
        return 1
