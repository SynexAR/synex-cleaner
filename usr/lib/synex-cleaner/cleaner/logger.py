#!/usr/bin/env python3
# Synex Cleaner - Logging helpers

from __future__ import annotations

import os
import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Optional, Dict, Any


LOG_DIR_ROOT = Path("/var/log/synex-cleaner")
LOG_DIR_FALLBACK = Path("/tmp/synex-cleaner")


@dataclass
class RunContext:
    run_id: str
    logfile: Path
    json_events: bool = False
    # If False, do NOT print to stdout (useful for commands that must output pure JSON)
    print_stdout: bool = True


def _now_id() -> str:
    return datetime.now().strftime("%Y%m%d-%H%M%S")


def init_run_context(prefix: str = "run", json_events: bool = False, print_stdout: bool = True) -> RunContext:
    run_id = f"{prefix}-{_now_id()}"
    logdir = LOG_DIR_ROOT if os.geteuid() == 0 else LOG_DIR_FALLBACK
    logdir.mkdir(parents=True, exist_ok=True)
    logfile = logdir / f"{run_id}.log"
    logfile.touch(exist_ok=True)
    return RunContext(run_id=run_id, logfile=logfile, json_events=json_events, print_stdout=print_stdout)


def _write_logfile(ctx: RunContext, line: str) -> None:
    try:
        with ctx.logfile.open("a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass


def emit_event(
    ctx: RunContext,
    event: str,
    task_id: str,
    message: str,
    extra: Optional[Dict[str, Any]] = None
) -> None:
    payload: Dict[str, Any] = {
        "event": event,
        "timestamp": datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ"),
        "task_id": task_id,
        "message": message,
        "run_id": ctx.run_id,
    }
    if extra:
        payload.update(extra)

    line = json.dumps(payload, ensure_ascii=False)
    _write_logfile(ctx, line)
    if ctx.print_stdout:
        print(line)


def log_line(ctx: RunContext, level: str, message: str, task_id: str = "") -> None:
    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    line = f"[{ts}] [{level}] {message}"
    _write_logfile(ctx, line)
    if ctx.print_stdout:
        print(line)


def info(ctx: RunContext, msg: str, task_id: str = "") -> None:
    if ctx.json_events:
        emit_event(ctx, "info", task_id, msg)
    else:
        log_line(ctx, "INFO", msg, task_id=task_id)


def warn(ctx: RunContext, msg: str, task_id: str = "") -> None:
    if ctx.json_events:
        emit_event(ctx, "warn", task_id, msg)
    else:
        log_line(ctx, "WARN", msg, task_id=task_id)


def ok(ctx: RunContext, msg: str, task_id: str = "") -> None:
    if ctx.json_events:
        emit_event(ctx, "ok", task_id, msg)
    else:
        log_line(ctx, "OK", msg, task_id=task_id)


def error(ctx: RunContext, msg: str, task_id: str = "") -> None:
    if ctx.json_events:
        emit_event(ctx, "error", task_id, msg)
    else:
        log_line(ctx, "ERROR", msg, task_id=task_id)