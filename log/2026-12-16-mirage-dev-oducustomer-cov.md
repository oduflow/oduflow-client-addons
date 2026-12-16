# 2026-12-16 — mirage-dev — oducustomer-cov JavaScript tests and removal

## Context and Status

- Purpose and scope: run Odoo Hoot (JavaScript unit) tests for OduCustomer in headless
  Chrome, measure JavaScript coverage, run the complete `/oducustomer` suite once, then
  remove the environment. Continues the
  [2026-12-15 entry](2026-12-15-mirage-dev-oducustomer-cov.md); the first operations below
  happened late on 2026-12-15 UTC and are recorded here because that entry was already closed.
- Operation start/end (UTC): 2026-12-15 20:06 — 2026-12-16 18:22. The session was
  interrupted by a usage limit from 2026-12-15 20:18 to 2026-12-16 17:34; the environment
  stayed running and idle in between.
- Operator and tool/MCP instance: Claude (Claude Code agent and its subagents) through the
  `mirage-dev` HTTP MCP server, from the `paseo` workbench container.
- Oduflow instance/team: mirageflow.dev, team 1.
- Environment/database and service names/IDs: environment `oducustomer-cov`, database
  `oduflow_1_oducustomer-cov`, container `oduflow-1-oducustomer-cov-odoo`.
- Initial state and dependencies: environment stopped since 2026-12-15 19:59, as left by
  the previous entry. No other environment or service was touched.
- Status: succeeded; environment deleted.
- Provenance: executed now.

## Source and Images

- Repository URL, branch and deployed commit: managed clone unchanged at `ab74168`
  (`litnimax/oducustomer-20.0`). Code under test was side-loaded from the local branch
  `oducustomer-20.0-test-coverage` as described in the previous entry (final run: the tree
  of commit `d6967c7`).
- Odoo version/image: `odoo:20.0` (20.0-20261203), Ubuntu 24.04.5 arm64, PostgreSQL 16.15.
- Service image tags and resolved digests (unknown if unavailable): image digest unknown.
  Chrome for Testing 160.0.8195.19 `linux-arm64`, archive
  `https://cdn.playwright.dev/builds/cft/160.0.8195.19/linux-arm64/chrome-linux-arm64.zip`,
  210,399,274 bytes, SHA-256
  `ec3473850f295bdb38f8452a9e98d2e0ec270f2344791545d8e3ad9228248b30`.
- Configuration paths and content/diffs or links pinned to the applied revision: no Odoo
  configuration change. `/tmp/oc/run.sh` gained `export ODOO_BROWSER_BIN=/tmp/oc/bin/chromium`.

## Network and Persistence

- Public URLs, TLS and published routes/ports: unchanged default route, not used.
- Internal container names, networks, API endpoints and ports: test processes used loopback
  HTTP ports 8170 and 8175–8179 and gevent ports 8270 and 8275–8279 in the container.
- VPN prefixes, DNS, tags and ACL policy: not applicable.
- Volumes, mount paths, access modes, ownership and backup scope: scratch files under
  `/tmp/oc` (Chrome in `/tmp/oc/chrome`, Python `websocket-client` in `/tmp/oc/pylib`,
  measurement scripts in `/tmp/oc/jscov`). All removed with the environment.
- Non-secret environment variables and runtime options: `ODOO_BROWSER_BIN`,
  `PYTHONPATH=/tmp/oc/pylib`, and for measurement runs `JSCOV=1`, `OC_JSCOV_DIR`.

## Credentials

- Variable names and storage references only (values: `<redacted>`): unchanged from the
  previous entry; no value was printed or recorded.
- Provisioning, issue/expiry times and rotation/revocation procedure: all credentials of
  the environment were revoked by `delete_environment`.

## Backup and Rollback

- Backup/snapshot reference, timestamp and restore prerequisites: no backup taken. Nothing
  in the environment is needed again; the tests and the coverage figures are in the branch
  and in the task report.
- Rollback steps and actual result, or explicitly not performed: not applicable. To measure
  again, recreate the environment as in the previous entry and repeat the steps below.

## Operations

### 2026-12-15 20:06 UTC — start the environment

- Preconditions and intended change: environment stopped; JavaScript tests requested.
- Exact tool/command and sanitized arguments, including configuration changes:
  `start_environment(env_name="oducustomer-cov")`.
- Executed / planned / unverified: executed.
- Job/output ID, exit status and observed result: containers started. The tool warned that
  Odoo was not ready within 120 seconds; `/web/health` returned 200 at 20:07 and `/tmp/oc`
  was intact.
- Failure and corrective action, if any: none needed.

### 2026-12-15 20:07 UTC — install Chrome

- Preconditions and intended change: the image has no browser, so Odoo cannot run Hoot
  tests. The root package install was approved by the user for this environment only (the
  approval was relayed by the coordinating agent).
- Exact tool/command and sanitized arguments, including configuration changes:
  1. As `odoo`: `pip install --user --break-system-packages playwright`, then
     `python3 -m playwright install chromium` — failed: the bundled Node needs
     `libatomic.so.1`. Playwright was not used further; the unused Python package stayed in
     `/var/lib/odoo/.local`.
  2. As `odoo`: downloaded the Chrome for Testing archive named above with `curl` and
     unpacked it to `/tmp/oc/chrome`; `ldd` listed 17 missing shared libraries.
  3. As `root` (`run_odoo_command(user="root")`): `apt-get update` and
     `apt-get install -y --no-install-recommends libnspr4 libnss3 libatk1.0-0t64
     libatk-bridge2.0-0t64 libdbus-1-3 libcups2t64 libxkbcommon0 libasound2t64 libgbm1
     libpango-1.0-0 libxcomposite1 libxdamage1 libxfixes3 libxrandr2 libatspi2.0-0t64`
     (apt added their dependencies). Nothing else was installed as root.
  4. As `odoo`: `ln -sf /tmp/oc/chrome/chrome-linux-arm64/chrome /tmp/oc/bin/chromium`.
  5. As `odoo`, by the interrupted subagent: `websocket-client` 1.9.2 placed in
     `/tmp/oc/pylib` (Odoo's browser driver needs it; the exact command was not recorded).
- Executed / planned / unverified: executed.
- Job/output ID, exit status and observed result: `ldd` reports no missing library;
  `chromium --version` prints `Google Chrome for Testing 160.0.8195.19`; a headless
  `--dump-dom` of `http://127.0.0.1:8069/web/login` returned the page.
- Failure and corrective action, if any: step 1 as described.

### 2026-12-15 20:12 — 2026-12-16 18:16 UTC — Hoot test runs and coverage tooling

- Preconditions and intended change: run the addon's Hoot suites through Odoo's own
  cross-module runners (`web`: `WebSuite.test_unit_desktop`, `MobileWebSuite.test_unit_mobile`).
- Exact tool/command and sanitized arguments, including configuration changes:
  - `/tmp/oc/runjs.sh <slot> <store_fname> [tags]`: side-loads the upload and runs
    `odoo -d oduflow_1_oducustomer-cov --addons-path=/tmp/oc/s<slot>/addons --test-enable
    --test-tags /oducustomer:WebSuite,/oducustomer:MobileWebSuite --stop-after-init
    --http-port=<8170+slot> --gevent-port=<8270+slot> --max-cron-threads=0 --log-level=test`
    with `ODOO_BROWSER_BIN` and `PYTHONPATH=/tmp/oc/pylib`.
  - `/tmp/oc/jscov.sh <slot> <store_fname>`: the desktop suite through
    `/tmp/oc/jscov/odoo_jscov.py`, a launcher that wraps Odoo's `ChromeBrowser` to add
    `debug=assets`, send `Profiler.startPreciseCoverage {callCount, detailed}` before
    navigation and `Profiler.takePreciseCoverage` before the browser closes;
    `/tmp/oc/jscov/report.py` maps the V8 ranges of the un-minified bundle to source lines.
  - Slots 5–9 were used by five subagents, partly in parallel; slot 0 for the final runs.
- Executed / planned / unverified: executed.
- Job/output ID, exit status and observed result: see Verification.
- Failure and corrective action, if any: the session stopped at 20:18 on 2026-12-15 on a
  usage limit and resumed at 17:34 on 2026-12-16; defunct Chrome processes from the
  interrupted run were left in the container and did no harm.

### 2026-12-16 18:22 UTC — delete the environment

- Preconditions and intended change: all results copied into the task report; removal
  requested by the user.
- Exact tool/command and sanitized arguments, including configuration changes:
  `delete_environment(env_name="oducustomer-cov")` (branch deletion not requested).
- Executed / planned / unverified: executed.
- Job/output ID, exit status and observed result: `Environment 'oducustomer-cov' has been torn down.`
- Failure and corrective action, if any: none.

## Verification

| Time (UTC) | Check / command | Expected | Observed | Evidence / output ID |
| --- | --- | --- | --- | --- |
| 12-15 20:08 | `chromium --version`, headless `--dump-dom` | browser runs | Chrome for Testing 160.0.8195.19; login page returned | tool response |
| 12-15 20:18 | `runjs.sh 5`, first suite | Hoot passes on desktop and mobile | 5 tests passed in each; 0 failed, 0 errors of 2 Odoo tests | `/tmp/oc/s5/out/js.log` |
| 12-16 18:16 | `jscov.sh 0 <store_fname>` | desktop suite passes; coverage table | 228 tests passed (1420 assertions); 6 of 1667 code lines never executed, 232 of 232 functions called, 22 of 22 Owl templates compiled | `/tmp/oc/s0/out/jscov.txt` |
| 12-16 18:19 | `PYTHONPATH=/tmp/oc/pylib sh /tmp/oc/run.sh 0 <store_fname> /oducustomer` | Python and JavaScript pass together | 0 failed, 0 errors of 507 Odoo tests; Hoot desktop 228 passed, mobile 226 passed; Python coverage unchanged (16 of 8792 statements missed) | `/tmp/oc/s0/out/odoo.log`, `cov.txt` |
| 12-16 18:22 | `list_environments` | `oducustomer-cov` absent | absent; only `pmigration`, `staging` and `accounting` are listed, unchanged | tool response |

Not run: tours (none were needed), the standalone service image, public routes.

## Final State and Follow-up

- Running/stopped services and deployed revision: environment `oducustomer-cov` no longer
  exists. The other environments and services of the instance were not changed.
- Cleanup of temporary devices, keys, files and test resources: container scratch data,
  Chrome, the apt packages and the database were removed with the environment. Scratch
  files remain under `/tmp/oc-cov` on the workbench.
- Remaining limitations and unverified behavior: coverage can no longer be re-measured
  without a new environment. A standard environment needs a Chrome binary and the Python
  `websocket-client` package for `--test-tags /oducustomer` to run the Hoot suites;
  without them Odoo skips those two cross-module tests.
- Follow-up owner/action/date: none for this environment.
- Related guide and previous/next journal entries:
  [2026-12-15 — OduCustomer test-coverage environment](2026-12-15-mirage-dev-oducustomer-cov.md).
