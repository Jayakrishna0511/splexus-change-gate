#!/usr/bin/env sh
# Runs every test suite and writes the combined output to docs/TEST_RESULTS.txt.
cd "$(dirname "$0")/.." || exit 1
OUT=docs/TEST_RESULTS.txt
{
  echo "== Change Gate test results ($(date -u '+%Y-%m-%d %H:%M UTC'), $(python --version 2>&1))"
  echo
  echo "== 1. Main suite (app/)"
  python -m unittest discover -s tests -v 2>&1
  echo
  echo "== 2. Legacy defect tests against the ORIGINAL legacy code (expected: 7 failures)"
  LEGACY_TARGET=original python -m unittest legacy/test_defects.py 2>&1 | grep -E "^(FAIL:|Ran|OK|FAILED)"
  echo
  echo "== 3. Legacy defect tests against the FIXED legacy code (expected: OK)"
  LEGACY_TARGET=fixed python -m unittest legacy/test_defects.py -v 2>&1
  echo
  echo "== 4. The legacy team's own suite against the FIXED code (expected: OK)"
  python -m unittest legacy/test_original_suite.py 2>&1
} > "$OUT"
grep -E "^(==|Ran|OK|FAILED)" "$OUT"
echo "Full output: $OUT"
