#!/usr/bin/env bash
# Investigate the teaching cases and build one interactive report.
set -e
cd "$(dirname "$0")"
python3 -m coldcase investigate \
    cases/03_masked/loyalty.py cases/04_unrevealed/rover.py cases/02_boundary/cinema.py \
    cases/01_unreached/greenhouse.py cases/05_equivalent/podium.py \
    cases/06_stateful/turnstile.py cases/07_absorbed/access.py \
    --tests cases --title "ColdCase: teaching cases" --html report.html
echo
echo "Open report.html in a browser."
