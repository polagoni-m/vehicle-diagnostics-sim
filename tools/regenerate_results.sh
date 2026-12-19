#!/usr/bin/env bash
# Regenerates everything under results/ and the README results block.
# Pass 1 bootstraps without the README/results consistency tests (they read the files this
# script is about to write); passes 2 and 3 run the full suite, and the README is rendered
# from the run before. Pass 3 is the committed run and must be fully green.
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p results
python tools/measure.py > /dev/null
python tools/plot_daq.py
python tools/session_log.py
python -m pytest -q --vds-results results/test_results.json --deselect tests/test_results_consistency.py
python tools/report.py
python tools/trace_check.py || true   # SYS-040 is only covered by the deselected tests
python tools/render_readme.py --write
for pass in 2 3; do
  python -m pytest -q --vds-results results/test_results.json || [ "$pass" = 2 ]
  python tools/report.py
  python tools/trace_check.py || [ "$pass" = 2 ]
  python tools/render_readme.py --write
done
python tools/render_readme.py --check
