#!/bin/sh
# Usage: jscov.sh <slot> <store_fname> [test-tags]
# Runs the OduCustomer desktop Hoot suite (default tags /oducustomer:WebSuite) once with V8 precise coverage
# (JSCOV=1 runjs.sh -> /tmp/oc/jscov/odoo_jscov.py), then prints the per-file line/function table of
# oducustomer/static/src/**/*.js built by /tmp/oc/jscov/report.py. The table is saved to
# /tmp/oc/s<slot>/out/jscov.txt; raw data (run-*.json, bundle text) stays in /tmp/oc/s<slot>/jscov.
# Coverage is measurement only: the Hoot verdict printed first still decides whether the tests pass.
SLOT="$1"
STORE="$2"
TAGS="${3:-/oducustomer:WebSuite}"
D=/tmp/oc/s$SLOT
[ -n "$SLOT" ] && [ -n "$STORE" ] || { echo "usage: jscov.sh <slot> <store_fname> [test-tags]"; exit 2; }
rm -rf "$D/out/jscov.txt" "$D/jscov"
JSCOV=1 sh /tmp/oc/runjs.sh "$SLOT" "$STORE" "$TAGS" | grep -v "JSCOV hooks installed"
if ! ls "$D"/jscov/run-*.json > /dev/null 2>&1; then
  echo "jscov: no coverage data recorded (upload missing, Odoo did not start or no page run); see $D/out/js.log"
  exit 1
fi
echo "---"
python3 /tmp/oc/jscov/report.py "$D/jscov" "$D/addons" --title "(tags: $TAGS)" > "$D/out/jscov.txt" 2>&1
STATUS=$?
cat "$D/out/jscov.txt"
exit $STATUS
