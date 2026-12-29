#!/usr/bin/env python3
# Synex Cleaner GUI - Main window (MVP)

from __future__ import annotations

import json
import threading
import os
from pathlib import Path
from typing import Any, Dict, List

import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Gtk, Adw, GLib

from gui.i18n import init_gettext, _, ngettext
from gui.runner import run_analyze_json, run_clean_pkexec, run_pkexec_capture, run_schedule_status_json, run_policy_status_json

TASKS_SYSTEM = [
    ("apt_clean", "APT: Clean cache"),
    ("apt_autoremove", "APT: Autoremove"),
    ("apt_purge", "APT: Purge on autoremove"),
    ("journald_set", "Journald: Apply retention policy"),
    ("journald_vacuum", "Journald: Vacuum now"),
    ("coredumps", "Coredumps: Clean old files"),
    ("logfiles_clean", "Rotated logs: Clean old files"),
]

# Friendly titles for event task_id mapping (translated via gettext)
TASK_TITLES = {
    "apt_clean": _("APT: Clean cache"),
    "apt_autoremove": _("APT: Autoremove"),
    "apt_purge": _("APT: Purge on autoremove"),
    "journald_set": _("Journald: Apply retention policy"),
    "journald_vacuum": _("Journald: Vacuum now"),
    "coredumps": _("Coredumps: Clean old files"),
    "logfiles_clean": _("Rotated logs: Clean old files"),
    "run": _("Run"),
}


def main() -> int:
    init_gettext()
    app = SynexCleanerApp()
    return app.run([])


class SynexCleanerApp(Adw.Application):
    def __init__(self) -> None:
        super().__init__(application_id="ar.synex.cleaner")
        self.connect("activate", self.on_activate)

        style = Adw.StyleManager.get_default()
        style.set_color_scheme(Adw.ColorScheme.FORCE_DARK)

    def on_activate(self, app: Adw.Application) -> None:
        win = MainWindow(application=app)
        win.present()


class MainWindow(Adw.ApplicationWindow):
    def __init__(self, **kwargs) -> None:
        super().__init__(**kwargs)
        self.set_title(_("Synex Cleaner"))
        self.set_icon_name("synex-cleaner-gui")
        self.set_default_size(900, 520)

        self._toggles: Dict[str, Adw.SwitchRow] = {}
        self._size_rows: Dict[str, Adw.SwitchRow] = {}

        # Layout
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.set_content(root)

        header = Adw.HeaderBar()
        root.append(header)

        self.btn_analyze = Gtk.Button(label=_("Analyze"))
        self.btn_analyze.connect("clicked", self.on_analyze_clicked)
        header.pack_start(self.btn_analyze)

        self.btn_clean = Gtk.Button(label=_("Clean"))
        self.btn_clean.add_css_class("suggested-action")
        self.btn_clean.connect("clicked", self.on_clean_clicked)
        header.pack_end(self.btn_clean)

        content = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        content.set_margin_top(12)
        content.set_margin_bottom(12)
        content.set_margin_start(12)
        content.set_margin_end(12)
        root.append(content)

        # Left: tasks list
        left = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        left.set_hexpand(False)
        left.set_vexpand(True)
        content.append(left)

        left_title = Gtk.Label(label=_("System Tasks"))
        left_title.set_xalign(0.0)
        left_title.add_css_class("title-3")
        left.append(left_title)

        group = Adw.PreferencesGroup()
        left.append(group)

        for task_id, title_en in TASKS_SYSTEM:
            row = Adw.SwitchRow(title=_(title_en), subtitle=_("Size: (unknown)"))
            group.add(row)
            self._toggles[task_id] = row
            self._size_rows[task_id] = row
            
        # Right: details/log
        right = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        right.set_hexpand(True)
        right.set_vexpand(True)
        content.append(right)

        right_title = Gtk.Label(label=_("Details / Output"))
        right_title.set_xalign(0.0)
        right_title.add_css_class("title-3")
        right.append(right_title)

        # --- Automation (systemd timer) ---
        self.auto_row = Adw.SwitchRow(title=_("Automatic maintenance"))
        right.append(self.auto_row)

        # Suffix widgets (dropdown + button) inside the row
        suffix = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)

        self.auto_combo = Gtk.DropDown.new_from_strings([_("Daily (00:00)"), _("Weekly (Mon 00:00)")])
        suffix.append(self.auto_combo)

        self.auto_apply = Gtk.Button(label=_("Apply"))
        suffix.set_halign(Gtk.Align.END)
        suffix.set_valign(Gtk.Align.CENTER)

        self.auto_combo.set_hexpand(False)
        self.auto_combo.set_valign(Gtk.Align.CENTER)

        self.auto_apply.set_hexpand(False)
        self.auto_apply.set_valign(Gtk.Align.CENTER)
        self.auto_apply.connect("clicked", self.on_apply_schedule_clicked)
        suffix.append(self.auto_apply)

        self.auto_row.add_suffix(suffix)
        self.auto_row.set_activatable_widget(self.auto_row)  # makes the row clickable (optional)

        self.auto_status = Gtk.Label(label=_("Schedule: unknown"))
        self.auto_status.set_xalign(0.0)
        self.auto_status.add_css_class("dim-label")
        right.append(self.auto_status)
        # --- End Automation ---

        # --- System Policy (journald/coredumps/logfiles) ---
        policy_frame = Gtk.Frame()
        policy_frame.set_label(_("System policy"))
        policy_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        policy_box.set_margin_top(8)
        policy_box.set_margin_bottom(8)
        policy_box.set_margin_start(8)
        policy_box.set_margin_end(8)
        policy_frame.set_child(policy_box)

        # Row: APT cache cleanup mode
        row0 = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        lbl_apt_mode = Gtk.Label(label=_("APT cache cleanup mode"))
        lbl_apt_mode.set_xalign(0.0)
        lbl_apt_mode.set_hexpand(True)

        self.combo_apt_cache_mode = Gtk.DropDown.new_from_strings([
            _("Autoclean (obsolete packages only)"),
            _("Clean (all cached packages)"),
        ])
        self.combo_apt_cache_mode.set_hexpand(False)
        row0.append(lbl_apt_mode)
        row0.append(self.combo_apt_cache_mode)
        policy_box.append(row0)

        # Row: Journald days
        row1 = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        lbl_j_days = Gtk.Label(label=_("Journald retention (days)"))
        lbl_j_days.set_xalign(0.0)
        lbl_j_days.set_hexpand(True)

        adj_j_days = Gtk.Adjustment(value=7, lower=1, upper=365, step_increment=1, page_increment=10)
        self.spin_journald_days = Gtk.SpinButton(adjustment=adj_j_days, climb_rate=1, digits=0)
        row1.append(lbl_j_days)
        row1.append(self.spin_journald_days)
        policy_box.append(row1)

        # Row: Journald max use
        row2 = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        lbl_j_max = Gtk.Label(label=_("Journald max use (e.g. 1G, 500M)"))
        lbl_j_max.set_xalign(0.0)
        lbl_j_max.set_hexpand(True)

        self.entry_journald_maxuse = Gtk.Entry()
        self.entry_journald_maxuse.set_placeholder_text("1G")
        row2.append(lbl_j_max)
        row2.append(self.entry_journald_maxuse)
        policy_box.append(row2)

        # Row: Coredumps days
        row3 = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        lbl_c_days = Gtk.Label(label=_("Coredumps retention (days)"))
        lbl_c_days.set_xalign(0.0)
        lbl_c_days.set_hexpand(True)

        adj_c_days = Gtk.Adjustment(value=30, lower=1, upper=365, step_increment=1, page_increment=10)
        self.spin_coredump_days = Gtk.SpinButton(adjustment=adj_c_days, climb_rate=1, digits=0)
        row3.append(lbl_c_days)
        row3.append(self.spin_coredump_days)
        policy_box.append(row3)

        # Row: Logfiles days
        row4 = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        lbl_l_days = Gtk.Label(label=_("Rotated logs keep (days)"))
        lbl_l_days.set_xalign(0.0)
        lbl_l_days.set_hexpand(True)

        adj_l_days = Gtk.Adjustment(value=30, lower=1, upper=365, step_increment=1, page_increment=10)
        self.spin_logfiles_days = Gtk.SpinButton(adjustment=adj_l_days, climb_rate=1, digits=0)
        row4.append(lbl_l_days)
        row4.append(self.spin_logfiles_days)
        policy_box.append(row4)

        # Row: Apply button
        row5 = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        row5.set_halign(Gtk.Align.END)

        self.policy_apply = Gtk.Button(label=_("Apply policy"))
        self.policy_apply.connect("clicked", self.on_apply_policy_clicked)
        row5.append(self.policy_apply)
        policy_box.append(row5)

        right.append(policy_frame)
        # --- End System Policy ---

        self.progress = Gtk.ProgressBar()
        self.progress.set_show_text(True)
        self.progress.set_fraction(0.0)
        self.progress.set_text(_("Idle"))
        right.append(self.progress)

        # Track progress state for the current run
        self._selected_tasks: List[str] = []
        self._done_tasks: set[str] = set()

        self.output = Gtk.TextView()
        self.output.set_editable(False)
        self.output.set_monospace(True)
        self.output.set_vexpand(True)
        sc = Gtk.ScrolledWindow()
        sc.set_vexpand(True)
        sc.set_hexpand(True)
        sc.set_child(self.output)
        right.append(sc)

        self._load_ui_state()
        self.connect("close-request", self._on_close_request)
        self._refresh_schedule_status()
        self._refresh_policy_status()
        self._log(_("Ready."))

    def _log(self, text: str) -> None:
        buf = self.output.get_buffer()
        end = buf.get_end_iter()
        buf.insert(end, text + "\n")

    def _reset_progress(self) -> None:
        self._selected_tasks = []
        self._done_tasks = set()
        self.progress.set_fraction(0.0)
        self.progress.set_text(_("Idle"))
    
    def _ui_state_path(self) -> Path:
        # ~/.config/synex-cleaner/gui.json
        cfg_home = os.environ.get("XDG_CONFIG_HOME")
        if cfg_home:
            base = Path(cfg_home)
        else:
            base = Path.home() / ".config"
        return base / "synex-cleaner" / "gui.json"

    def _load_ui_state(self) -> None:
        """
        Load toggle states from ~/.config/synex-cleaner/gui.json
        """
        path = self._ui_state_path()
        if not path.exists():
            return
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            enabled = set(data.get("enabled", []))
            for task_id, sw in self._toggles.items():
                sw.set_active(task_id in enabled)
        except Exception as e:
            print(f"{_('ERROR')}: {_('Failed to load UI settings')}: {e}")

    def _save_ui_state(self) -> None:
        """
        Save toggle states to ~/.config/synex-cleaner/gui.json
        """
        path = self._ui_state_path()
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            enabled = [task_id for task_id, sw in self._toggles.items() if sw.get_active()]
            payload = {"enabled": enabled}
            path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        except Exception as e:
            print(f"{_('ERROR')}: {_('Failed to save UI settings')}: {e}")
    
    def _on_close_request(self, *_args) -> bool:
        self._save_ui_state()
        return False  # allow window to close
    
    def _refresh_schedule_status(self) -> None:
        def worker():
            try:
                st = run_schedule_status_json()
                GLib.idle_add(self._apply_schedule_status, st)
            except Exception as e:
                GLib.idle_add(self.auto_status.set_text, _("Schedule: error"))
                GLib.idle_add(self._log, f"{_('ERROR')}: {e}")

        threading.Thread(target=worker, daemon=True).start()
    
    def _refresh_policy_status(self) -> None:
        def worker():
            try:
                st = run_policy_status_json()
                GLib.idle_add(self._apply_policy_status, st)
            except Exception as e:
                GLib.idle_add(self._log, f"{_('ERROR')}: {e}")

        threading.Thread(target=worker, daemon=True).start()


    def _apply_policy_status(self, st: Dict[str, Any]) -> None:
        # Expected keys from CLI policy --show:
        # apt_cache_mode, journald_days, journald_maxuse, coredump_days, logfiles_days
        try:
            apt_mode = str(st.get("apt_cache_mode", "autoclean"))
            jd = int(st.get("journald_days", 7))
            jm = str(st.get("journald_maxuse", "1G"))
            cd = int(st.get("coredump_days", 30))
            ld = int(st.get("logfiles_days", 30))

            self.combo_apt_cache_mode.set_selected(1 if apt_mode == "clean" else 0)
            self.spin_journald_days.set_value(jd)
            self.entry_journald_maxuse.set_text(jm)
            self.spin_coredump_days.set_value(cd)
            self.spin_logfiles_days.set_value(ld)
        except Exception:
            # Don't crash GUI if parsing fails
            pass

    def _apply_schedule_status(self, st: Dict[str, Any]) -> None:
        enabled = bool(st.get("enabled", False))
        interval = st.get("interval", "weekly")

        self.auto_row.set_active(enabled)

        # combo: 0=daily, 1=weekly
        self.auto_combo.set_selected(0 if interval == "daily" else 1)

        state = _("enabled") if enabled else _("disabled")
        interval_txt = _("daily") if interval == "daily" else _("weekly")
        self.auto_status.set_text(_("Schedule: %(state)s (%(interval)s)") % {"state": state, "interval": interval_txt})

    def on_apply_schedule_clicked(self, *_args) -> None:
        enabled = self.auto_row.get_active()
        interval = "daily" if self.auto_combo.get_selected() == 0 else "weekly"

        self._log(_("Applying schedule..."))

        def worker():
            try:
                # Persist to /etc config
                cp = run_pkexec_capture([
                    "schedule",
                    "--apply",
                    "--enabled", "true" if enabled else "false",
                    "--interval", interval,
                    "--json"
                ])

                if cp.returncode != 0:
                    raise RuntimeError(cp.stderr.strip() or "Failed to apply schedule")

                st = json.loads(cp.stdout) if cp.stdout else {}
                GLib.idle_add(self._apply_schedule_status, st)
                GLib.idle_add(self._log, _("Schedule applied."))

            except Exception as e:
                GLib.idle_add(self._log, f"{_('ERROR')}: {e}")

        threading.Thread(target=worker, daemon=True).start()
    
    def on_apply_policy_clicked(self, *_args) -> None:
        apt_cache_mode = "clean" if self.combo_apt_cache_mode.get_selected() == 1 else "autoclean"
        journald_days = int(self.spin_journald_days.get_value())
        journald_maxuse = self.entry_journald_maxuse.get_text().strip() or "1G"
        coredump_days = int(self.spin_coredump_days.get_value())
        logfiles_days = int(self.spin_logfiles_days.get_value())

        self._log(_("Applying policy..."))

        def worker():
            try:
                cp = run_pkexec_capture([
                    "policy", "--apply",
                    "--apt-cache-mode", apt_cache_mode,
                    "--journald-days", str(journald_days),
                    "--journald-maxuse", journald_maxuse,
                    "--coredump-days", str(coredump_days),
                    "--logfiles-days", str(logfiles_days),
                    "--json",
                ])

                if cp.returncode != 0:
                    raise RuntimeError(cp.stderr.strip() or "Failed to apply policy")

                st = json.loads(cp.stdout) if cp.stdout else {}
                GLib.idle_add(self._apply_policy_status, {
                    "apt_cache_mode": st.get("apt", {}).get("cache_mode", apt_cache_mode),
                    "journald_days": st.get("journald", {}).get("days", journald_days),
                    "journald_maxuse": st.get("journald", {}).get("max_use", journald_maxuse),
                    "coredump_days": st.get("coredumps", {}).get("days", coredump_days),
                    "logfiles_days": st.get("logfiles", {}).get("days", logfiles_days),
                })
                GLib.idle_add(self._log, _("Policy applied."))

            except Exception as e:
                GLib.idle_add(self._log, f"{_('ERROR')}: {e}")

        threading.Thread(target=worker, daemon=True).start()

    def _handle_line(self, line: str) -> None:
        line = line.strip()
        if not line:
            return

        # Try JSON events first (one JSON object per line)
        try:
            obj = json.loads(line)
            if isinstance(obj, dict) and "event" in obj:
                ev = obj.get("event", "")
                task = obj.get("task_id", "")
                msg = obj.get("message", "")

                if task:
                    title = TASK_TITLES.get(task, task)
                    self._log(f"[{ev}] {title}: {msg}")
                else:
                    self._log(f"[{ev}] {msg}")

                # Update progress when a task completes
                if ev in ("ok", "error") and task and task != "run":
                    if task in self._selected_tasks and task not in self._done_tasks:
                        self._done_tasks.add(task)
                        total = max(len(self._selected_tasks), 1)
                        done = len(self._done_tasks)
                        self.progress.set_fraction(done / total)
                        self.progress.set_text(_("%(done)d / %(total)d") % {"done": done, "total": total})

                return
        except Exception:
            pass

        # Fallback: raw text
        self._log(line)

    def on_analyze_clicked(self, *_args) -> None:
        self._log(_("Analyzing..."))
        self.btn_analyze.set_sensitive(False)

        def worker():
            try:
                data = run_analyze_json()
                GLib.idle_add(self._apply_analyze_result, data)
            except Exception as e:
                GLib.idle_add(self._log, f"{_('ERROR')}: {e}")
                GLib.idle_add(self.btn_analyze.set_sensitive, True)

        threading.Thread(target=worker, daemon=True).start()

    def _apply_analyze_result(self, data: Dict[str, Any]) -> None:
        tasks = data.get("tasks", [])
        id_to_bytes = {t.get("id"): int(t.get("size_bytes", 0)) for t in tasks}

        def fmt_bytes(n: int) -> str:
            for unit in ["B", "KB", "MB", "GB", "TB"]:
                if n < 1024 or unit == "TB":
                    return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
                n = n / 1024
            return f"{n:.1f} TB"

        apt_bytes = id_to_bytes.get("apt_cache", 0)
        self._size_rows["apt_clean"].set_subtitle(_("Size: ") + fmt_bytes(apt_bytes))
        self._size_rows["apt_autoremove"].set_subtitle(_("Size: ") + _("(calculated at runtime)"))
        self._size_rows["apt_purge"].set_subtitle(_("Size: ") + _("(calculated at runtime)"))

        j_bytes = id_to_bytes.get("journald", 0)
        self._size_rows["journald_set"].set_subtitle(_("Size: ") + _("(policy)"))
        self._size_rows["journald_vacuum"].set_subtitle(_("Size: ") + fmt_bytes(j_bytes))

        c_bytes = id_to_bytes.get("coredumps", 0)
        self._size_rows["coredumps"].set_subtitle(_("Size: ") + fmt_bytes(c_bytes))

        l_bytes = id_to_bytes.get("logfiles_rotated", 0)
        self._size_rows["logfiles_clean"].set_subtitle(_("Size: ") + fmt_bytes(l_bytes))

        self._log(_("Analyze completed."))
        self.btn_analyze.set_sensitive(True)

    def on_clean_clicked(self, *_args) -> None:
        # Always initialize first (prevents UnboundLocalError)
        flags: List[str] = []
        selected_tasks: List[str] = []

        # If purge is enabled, autoremove must be enabled too
        if self._toggles["apt_purge"].get_active() and not self._toggles["apt_autoremove"].get_active():
            self._toggles["apt_autoremove"].set_active(True)

        # Translate toggles to CLI flags + tasks (tasks list is used for progress)
        if self._toggles["apt_clean"].get_active():
            flags.append("--apt-clean")
            selected_tasks.append("apt_clean")

        if self._toggles["apt_autoremove"].get_active():
            flags.append("--apt-autoremove")
            selected_tasks.append("apt_autoremove")

        if self._toggles["apt_purge"].get_active():
            flags.append("--apt-purge")
            # NOTE: Do NOT add "apt_purge" to selected_tasks; it is a mode of apt_autoremove.

        if self._toggles["journald_set"].get_active():
            flags.append("--journald-set-retention")
            selected_tasks.append("journald_set")

        if self._toggles["journald_vacuum"].get_active():
            flags.append("--journald-vacuum")
            selected_tasks.append("journald_vacuum")

        if self._toggles["coredumps"].get_active():
            flags.append("--coredumps-vacuum")
            selected_tasks.append("coredumps")

        if self._toggles["logfiles_clean"].get_active():
            flags.append("--logfiles-clean")
            selected_tasks.append("logfiles_clean")

        if not flags:
            self._log(_("No tasks selected."))
            return

        self._selected_tasks = selected_tasks
        self._done_tasks = set()
        self.progress.set_fraction(0.0)
        self.progress.set_text(_("0 / %d") % len(self._selected_tasks))

        self._log(_("Running cleanup (requires admin privileges)..."))
        self.btn_clean.set_sensitive(False)

        def worker():
            try:
                proc = run_clean_pkexec(flags)

                if proc.stdout:
                    for line in proc.stdout:
                        GLib.idle_add(self._handle_line, line)
                if proc.stderr:
                    for line in proc.stderr:
                        GLib.idle_add(self._handle_line, line)

                rc = proc.wait()
                GLib.idle_add(self._log, _("Done.") if rc == 0 else f"{_('ERROR')}: exit code {rc}")
                if self._selected_tasks:
                    GLib.idle_add(self.progress.set_fraction, 1.0)
                    GLib.idle_add(self.progress.set_text, _("Done"))
            except Exception as e:
                GLib.idle_add(self._log, f"{_('ERROR')}: {e}")
            finally:
                GLib.idle_add(self.btn_clean.set_sensitive, True)

        threading.Thread(target=worker, daemon=True).start()