#!/usr/bin/env python3
# Synex Cleaner - i18n helpers (gettext)

from __future__ import annotations

import gettext
import os
from typing import Optional

DOMAIN = "synex-cleaner"
_trans: Optional[gettext.NullTranslations] = None


def _detect_locale_dir() -> str:
    # Dev mode:
    #   TEXTDOMAINDIR=./src/usr/share/locale LANG=es_ES.UTF-8 ./src/usr/bin/synex-cleaner-gui
    return os.environ.get("TEXTDOMAINDIR", "/usr/share/locale")


def init_gettext() -> None:
    global _trans
    localedir = _detect_locale_dir()

    # Use environment (LANG/LANGUAGE/LC_ALL) automatically; fallback keeps English if missing.
    _trans = gettext.translation(DOMAIN, localedir=localedir, fallback=True)

    # Also install for libraries/widgets that might rely on global _
    _trans.install()


def _(s: str) -> str:
    # Always use our translation object (never the process-global default)
    if _trans is None:
        init_gettext()
    return _trans.gettext(s)  # type: ignore[union-attr]


def ngettext(singular: str, plural: str, n: int) -> str:
    if _trans is None:
        init_gettext()
    return _trans.ngettext(singular, plural, n)  # type: ignore[union-attr]