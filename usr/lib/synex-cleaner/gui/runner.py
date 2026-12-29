#!/usr/bin/env python3
# Synex Cleaner GUI - backend runner (dev-safe)

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from typing import Any, Dict, List


def _detect_backend_path() -> Path:
    """
    Resolve the synex-cleaner backend path in a dev-safe way.

    Priority:
    1) If SYNEX_CLEANER_BACKEND is set, use it (absolute path recommended).
    2) If running from repo layout, use: <repo>/src/usr/bin/synex-cleaner.
    3) If /usr/bin/synex-cleaner exists, use installed backend.

    This priority is intentional for Synex development workflow:
    when the GUI is launched from the development tree, it must use the
    development backend instead of any older installed package.
    """
    env_override = os.environ.get("SYNEX_CLEANER_BACKEND")
    if env_override:
        p = Path(env_override).expanduser().resolve()
        if p.is_file():
            return p
        raise RuntimeError(f"SYNEX_CLEANER_BACKEND points to a missing file: {p}")

    # Dev mode: infer from this file path
    here = Path(__file__).resolve()
    # Expected dev layout:
    #   <repo>/src/usr/lib/synex-cleaner/gui/runner.py
    # We want:
    #   <repo>/src/usr/bin/synex-cleaner
    #
    # Path parents:
    #   parents[0] = .../src/usr/lib/synex-cleaner/gui
    #   parents[1] = .../src/usr/lib/synex-cleaner
    #   parents[2] = .../src/usr/lib
    #   parents[3] = .../src/usr
    try:
        dev_usr = here.parents[3]
        dev_backend = dev_usr / "bin" / "synex-cleaner"
        if dev_backend.is_file():
            return dev_backend
    except Exception:
        pass

    installed = Path("/usr/bin/synex-cleaner")
    if installed.is_file():
        return installed

    raise RuntimeError(
        "Cannot locate synex-cleaner backend.\n"
        "Tried:\n"
        " - SYNEX_CLEANER_BACKEND\n"
        " - <repo>/src/usr/bin/synex-cleaner (dev layout)\n"
        " - /usr/bin/synex-cleaner\n"
        "You can also set SYNEX_CLEANER_BACKEND to an absolute path."
    )


def _backend_cmd() -> List[str]:
    return [str(_detect_backend_path())]


def run_analyze_json() -> Dict[str, Any]:
    cmd = _backend_cmd() + ["analyze", "--json"]
    cp = subprocess.run(cmd, text=True, capture_output=True)
    if cp.returncode != 0:
        raise RuntimeError(cp.stderr.strip() or "Analyze failed")
    return json.loads(cp.stdout)


def run_clean_pkexec(flags: List[str]) -> subprocess.Popen:
    """
    Run the cleaner as root using pkexec, but always using the resolved backend path
    (dev-safe).
    """
    cmd = ["pkexec"] + _backend_cmd() + ["run", "--json-events"] + flags
    return subprocess.Popen(cmd, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)


def run_clean_user(flags: List[str]) -> subprocess.Popen:
    """
    Run as user (Stage 2 will use this).
    """
    cmd = _backend_cmd() + ["run", "--json-events"] + flags
    return subprocess.Popen(cmd, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)


def run_pkexec_capture(args: List[str]) -> subprocess.CompletedProcess:
    """
    Run synex-cleaner with pkexec and capture stdout/stderr.
    Useful for config/schedule/policy operations.
    """
    cmd = ["pkexec"] + _backend_cmd() + args
    return subprocess.run(cmd, text=True, capture_output=True)


def run_schedule_status_json() -> Dict[str, Any]:
    cmd = _backend_cmd() + ["schedule", "--status", "--json"]
    cp = subprocess.run(cmd, text=True, capture_output=True)
    if cp.returncode != 0:
        raise RuntimeError(cp.stderr.strip() or "Schedule status failed")
    return json.loads(cp.stdout)


def run_policy_status_json() -> Dict[str, Any]:
    cmd = _backend_cmd() + ["policy", "--show", "--json"]
    cp = subprocess.run(cmd, text=True, capture_output=True)
    if cp.returncode != 0:
        raise RuntimeError(cp.stderr.strip() or "Policy status failed")
    return json.loads(cp.stdout)
