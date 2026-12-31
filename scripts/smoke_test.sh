#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
python3 -m unittest discover -s tests -v
if [ "$#" -gt 0 ]; then
    python3 scripts/phase1_picoclaw_smoke.py "$1"
fi
