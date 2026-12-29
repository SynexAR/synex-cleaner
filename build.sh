#!/bin/bash
set -euo pipefail

PKG="synex-cleaner"

echo "[1/6] Clean previous build artifacts"
rm -rf debian/${PKG} debian/.debhelper debian/${PKG}.substvars debian/files debian/*.debhelper.log || true

echo "[2/6] Clean python caches in staged tree"
find usr/lib/synex-cleaner -type d -name "__pycache__" -prune -exec rm -rf {} + || true
find usr/lib/synex-cleaner -name "*.pyc" -delete || true

echo "[3/6] Verify locale mo exists"
test -f "usr/share/locale/es/LC_MESSAGES/synex-cleaner.mo"

echo "[4/6] Build .deb"
dpkg-buildpackage -us -uc

echo "[5/6] Output"
ls -lh ../${PKG}_*.deb 2>/dev/null || true

echo "[6/6] Install hint"
echo "sudo dpkg -i ../${PKG}_*.deb && sudo apt -f install"
