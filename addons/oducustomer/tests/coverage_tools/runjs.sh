#!/bin/sh
# Usage: runjs.sh <slot> <store_fname> [test-tags]
# Extracts the uploaded addon copy into /tmp/oc/s<slot>/addons and runs the OduCustomer Hoot
# (JavaScript unit) suites in headless Chrome through Odoo's own cross-module runners
# (web: WebSuite.test_unit_desktop / MobileWebSuite.test_unit_mobile). No module upgrade.
# Default tags run only our Hoot suites, desktop then mobile. Examples of other tags:
#   /oducustomer:WebSuite                                   desktop only
#   /oducustomer:MobileWebSuite                             mobile only
#   '/oducustomer:WebSuite[@oducustomer/broadcast/links]'   one suite (= one test file), desktop
#   '/oducustomer:WebSuite[@oducustomer/broadcast/links/<full test name>]'   one test
#   /oducustomer                                            everything (Python + both Hoot suites)
# Set JSCOV=1 to record V8 precise coverage (see /tmp/oc/jscov.sh; normally not called directly).
SLOT="$1"
TAGS="${3:-/oducustomer:WebSuite,/oducustomer:MobileWebSuite}"
D=/tmp/oc/s$SLOT
FS=/var/lib/odoo/.local/share/Odoo/filestore/oduflow_1_oducustomer-cov
rm -rf "$D/addons" && mkdir -p "$D/addons" "$D/out" || exit 2
tar xzf "$FS/$2" -C "$D/addons" || exit 2
cd "$D" || exit 2
export PGHOST="$HOST" PGUSER="$USER" PGPASSWORD="$PASSWORD" PGPORT="${PORT:-5432}"
export ODOO_BROWSER_BIN=/tmp/oc/bin/chromium PYTHONPATH="/tmp/oc/pylib${PYTHONPATH:+:$PYTHONPATH}"
LOG="$D/out/js.log"
if [ -n "$JSCOV" ]; then
  rm -rf "$D/jscov" && mkdir -p "$D/jscov" || exit 2
  export OC_JSCOV_DIR="$D/jscov"
  ODOO="python3 /tmp/oc/jscov/odoo_jscov.py"
else
  ODOO=/usr/bin/odoo
fi
START=$(date +%s)
timeout 3000 $ODOO -d oduflow_1_oducustomer-cov --addons-path="$D/addons" \
  --test-enable --test-tags "$TAGS" --stop-after-init --http-port=$((8170 + SLOT)) --gevent-port=$((8270 + SLOT)) \
  --max-cron-threads=0 --log-level=test > "$LOG" 2>&1
echo "odoo exit: $? ($(( $(date +%s) - START )) s) tags: $TAGS"
# Odoo verdict, suite starts, Hoot summary lines, Hoot failures (with a few lines of detail), Python-side errors.
grep -E "odoo.tests.result|odoo.tests.stats|Starting (Mobile)?WebSuite|skipped (Mobile)?WebSuite|\[HOOT\] (Test suite|Passed|Skipped|Failed|[0-9]+ tests?|Result)|FAIL: |ERROR: |ImportError|SyntaxError|ModuleNotFoundError|Chrome executable|JSCOV" "$LOG" \
  | sed -E 's/^[0-9-]+ [0-9:,]+ [0-9]+ //; s/oduflow_1_oducustomer-cov //' | cut -c1-300 | tail -40
N=$(grep -c '\[HOOT\] Test "' "$LOG")
if [ "$N" -gt 0 ]; then
  echo "--- $N failing Hoot test report(s); first lines of each (full text: $LOG) ---"
  grep -A14 '\[HOOT\] Test "' "$LOG" | cut -c1-240 | head -120
fi
