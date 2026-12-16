#!/bin/sh
# Usage: run.sh <slot> <store_fname> <test-tags>
# Extracts the uploaded addon copy into /tmp/oc/s<slot> and runs its post-install Odoo tests
# under coverage.py (statement + branch). No module upgrade: only test/Python code may differ
# from the installed schema. Each slot has its own directory and HTTP port, so slots can run in parallel.
SLOT="$1"
D=/tmp/oc/s$SLOT
FS=/var/lib/odoo/.local/share/Odoo/filestore/oduflow_1_oducustomer-cov
rm -rf "$D/addons" && mkdir -p "$D/addons" "$D/out" || exit 2
tar xzf "$FS/$2" -C "$D/addons" || exit 2
cd "$D" || exit 2
export PGHOST="$HOST" PGUSER="$USER" PGPASSWORD="$PASSWORD" PGPORT="${PORT:-5432}"
export ODOO_BROWSER_BIN=/tmp/oc/bin/chromium
rm -f "$D"/.coverage "$D"/.coverage.*
timeout 1500 python3 -m coverage run --branch --data-file="$D/.coverage" --source="$D/addons/oducustomer" \
  /usr/bin/odoo -d oduflow_1_oducustomer-cov --addons-path="$D/addons" \
  --test-enable --test-tags "$3" --stop-after-init --http-port=$((8170 + SLOT)) --gevent-port=$((8270 + SLOT)) \
  --max-cron-threads=0 --log-level=test > "$D/out/odoo.log" 2>&1
echo "odoo exit: $?"
grep -E "odoo.tests.result|FAIL: |ERROR: Test|post-tests in|ImportError|SyntaxError|ModuleNotFoundError" "$D/out/odoo.log" | cut -c1-260 | tail -40
python3 -m coverage report --data-file="$D/.coverage" --omit='*/tests/*' -m > "$D/out/cov.txt" 2>&1
sed -i 's#^addons/oducustomer/##' "$D/out/cov.txt"
tail -1 "$D/out/cov.txt"
