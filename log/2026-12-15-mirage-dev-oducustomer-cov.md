# 2026-12-15 — mirage-dev — oducustomer-cov test-coverage environment

## Context and Status

- Purpose and scope: provide an Odoo 20 runtime to execute the OduCustomer Odoo test
  suite under coverage.py for the PR #6 test-coverage branch. Tests only; no service
  image, worker, Mailpit or public route was created or changed.
- Operation start/end (UTC): 2026-12-15 18:42 — 20:00.
- Operator and tool/MCP instance: Claude (Claude Code agent and its subagents) through the
  `mirage-dev` HTTP MCP server, from the `paseo` workbench container on the same team network.
- Oduflow instance/team: mirageflow.dev, team 1. This is not the instance that hosts the
  `oducustomer-20` environment of the earlier OduCustomer entries (oduflow.io, not reachable
  from this session).
- Environment/database and service names/IDs: environment `oducustomer-cov`, database
  `oduflow_1_oducustomer-cov`, container `oduflow-1-oducustomer-cov-odoo`.
- Initial state and dependencies: no environment for this repository existed on the
  instance. Three unrelated Odoo 19 environments of another project (`pmigration`,
  `staging`, `accounting`) and the team services were listed and not touched. Shared
  PostgreSQL cluster `oduflow-db:5432`.
- Status: succeeded.
- Provenance: executed now.

## Source and Images

- Repository URL, branch and deployed commit:
  `https://github.com/oduflow/oduflow-client-addons.git`, branch
  `litnimax/oducustomer-20.0` at `ab74168` (the PR head) in the managed clone
  `/mnt/extra-addons`. The code under test is the local, unpushed branch
  `oducustomer-20.0-test-coverage`; a copy of `addons/oducustomer` from that worktree is
  side-loaded into `/tmp/oc/s<slot>/addons` in the container for every run (see Operations).
- Odoo version/image: `odoo:20.0`, server reports `20.0-20261203`, Python 3.12.3,
  wkhtmltopdf at `/usr/local/bin/wkhtmltopdf`. PostgreSQL server 16.15.
- Service image tags and resolved digests (unknown if unavailable): image digest unknown —
  not reported by the tooling.
- Configuration paths and content/diffs or links pinned to the applied revision:
  `/etc/odoo/odoo.conf` unchanged (`max_cron_threads = 1`,
  `addons_path = /mnt/extra-addons/addons`, `http_interface = 0.0.0.0`).
  One database setting was added: `ir.config_parameter` `report.url = http://127.0.0.1:8069`.

## Network and Persistence

- Public URLs, TLS and published routes/ports:
  `https://oducustomer-cov.oduflow.mirageflow.dev` (Oduflow default route; not used by the
  tests and not reachable from inside the container).
- Internal container names, networks, API endpoints and ports:
  `oduflow-1-oducustomer-cov-odoo:8069` on the team bridge (used from the workbench
  container for uploads). Test processes use loopback HTTP ports 8170–8174 and gevent ports
  8270–8274 inside the container.
- VPN prefixes, DNS, tags and ACL policy: not applicable.
- Volumes, mount paths, access modes, ownership and backup scope: Oduflow-managed
  workspace `/var/lib/docker/volumes/oduflow-data/_data/team_1/workspaces/oducustomer-cov`.
  Filestore at `/var/lib/odoo/.local/share/Odoo/filestore/oduflow_1_oducustomer-cov`.
  Scratch data in `/tmp/oc` in the container layer. Disposable; no backup scope.
- Non-secret environment variables and runtime options: defaults only; template `none`.

## Credentials

- Variable names and storage references only (values: `<redacted>`): the container
  environment variables `HOST`, `USER`, `PASSWORD` provisioned by Oduflow are exported as
  `PGHOST`, `PGUSER`, `PGPASSWORD` inside `/tmp/oc/run.sh`; the password was never printed
  or recorded. Uploads used the administrator login of the scratch database over the team
  network; it is the platform default for a scratch database, was not rotated and is not
  recorded here.
- Provisioning, issue/expiry times and rotation/revocation procedure: created by
  `create_environment`; revoked with the environment on `delete_environment`.

## Backup and Rollback

- Backup/snapshot reference, timestamp and restore prerequisites: no backup taken; the
  database holds only module data and uploaded test tarballs.
- Rollback steps and actual result, or explicitly not performed: no rollback performed.
  To remove everything: `delete_environment(env_name="oducustomer-cov")`.

## Operations

### 18:43 UTC — local PostgreSQL attempt (failed, no Oduflow change)

- Preconditions and intended change: run Odoo 20 from source on the workbench with a
  rootless PostgreSQL 17 under `/tmp/oc-cov`.
- Exact tool/command and sanitized arguments, including configuration changes: downloaded
  the Odoo 20.0 source archive and PostgreSQL 17.12 binaries to `/tmp/oc-cov`; `initdb` /
  `pg_ctl start`.
- Executed / planned / unverified: downloads executed; both database commands were denied
  by the session's permission system and never ran.
- Job/output ID, exit status and observed result: no database was started.
- Failure and corrective action, if any: used an Oduflow environment instead. The Odoo
  source tree stayed as a read-only reference.

### 18:45 UTC — create environment

- Preconditions and intended change: an Odoo 20 environment with PostgreSQL 16 or newer.
- Exact tool/command and sanitized arguments, including configuration changes:
  1. `create_environment(branch="oducustomer-20.0-test-coverage", env_name="oducustomer-cov",
     template_name="none", odoo_image="odoo:20.0", local_path=<worktree path on the
     projects volume>)` — rejected: `HTTP MCP cannot use local_path`.
  2. `create_environment(branch="litnimax/oducustomer-20.0", env_name="oducustomer-cov",
     template_name="none", odoo_image="odoo:20.0",
     repo_url="https://github.com/oduflow/oduflow-client-addons.git")`.
- Executed / planned / unverified: executed.
- Job/output ID, exit status and observed result: provisioned in 42.3 s; `odoo -i base`
  completed; repository requirements installed.
- Failure and corrective action, if any: the first call failed as described; nothing was
  created by it. Nothing was pushed for this work, so the environment tracks the PR head.

### 18:47 UTC — coverage.py and side-load tooling

- Preconditions and intended change: measure line and branch coverage of unpushed code.
- Exact tool/command and sanitized arguments, including configuration changes:
  - `run_odoo_command`: `pip install --user --break-system-packages coverage`
    (coverage 7.18.0 in `/var/lib/odoo/.local`, user `odoo`, no root).
  - `write_file_in_odoo(path="/tmp/oc/run.sh")`: extracts an uploaded tarball into
    `/tmp/oc/s<slot>/addons` and runs
    `python3 -m coverage run --branch --data-file=/tmp/oc/s<slot>/.coverage
    --source=/tmp/oc/s<slot>/addons/oducustomer /usr/bin/odoo -d oduflow_1_oducustomer-cov
    --addons-path=/tmp/oc/s<slot>/addons --test-enable --test-tags <tags> --stop-after-init
    --http-port=<8170+slot> --gevent-port=<8270+slot> --max-cron-threads=0 --log-level=test`,
    then `python3 -m coverage report --omit='*/tests/*' -m`.
  - From the workbench, each upload creates or replaces one `ir.attachment` named
    `oc-cov-sync-<slot>` (a gzip tarball of `addons/oducustomer`) through
    `/web/session/authenticate` and `/web/dataset/call_kw`; the run script reads it from the
    filestore. The managed clone in `/mnt/extra-addons` was never edited.
- Executed / planned / unverified: executed.
- Job/output ID, exit status and observed result: tooling worked from the second upload on.
- Failure and corrective action, if any: the first upload used the removed `datas` field
  (Odoo 20 assertion) — switched to `raw`. The first run lacked database connection
  settings and assumed the wrong filestore path — both corrected in the script.

### 18:48 UTC — install oducustomer and baseline run

- Preconditions and intended change: install the addon from the side-loaded copy (review
  fixes applied, manifest 20.0.1.65.1) and run the existing suite.
- Exact tool/command and sanitized arguments, including configuration changes: the run
  script above with `-i oducustomer --test-tags /oducustomer` (first run only; later runs
  use neither `-i` nor `-u`).
- Executed / planned / unverified: executed.
- Job/output ID, exit status and observed result: module installed. 251 tests, 1 failure,
  1 error, 88% (776 of 8977 statements missed).
- Failure and corrective action, if any:
  - `test_pdf_real_rendering_claim_replay_and_smtp_retry` hung in wkhtmltopdf for two
    minutes until the process was killed (`pkill wkhtmltopdf`). Cause: `web.base.url` is the
    frozen public URL, which times out from inside the container. Fixed at 18:56 with
    `INSERT INTO ir_config_parameter (key, value, ...) VALUES ('report.url',
    'http://127.0.0.1:8069', ...)` through `psql` in the container.
  - `test_query_objects_relationship_and_publication_guards` assumed `base.user_admin` has
    Customer Marketing, which a fresh database does not grant. Fixed in the test.

### 18:57 UTC — optional modules

- Preconditions and intended change: five existing tests skip without Sales, Accounting
  with a chart, or CRM.
- Exact tool/command and sanitized arguments, including configuration changes:
  `install_odoo_modules(env_name="oducustomer-cov", modules="sale,account,crm")`.
- Executed / planned / unverified: executed.
- Job/output ID, exit status and observed result: exit 0, output `ae13c4b4`; 69 modules
  loaded; container restarted by the tool.
- Failure and corrective action, if any: none.

### 18:59–20:00 UTC — test and coverage runs

- Preconditions and intended change: iterate on new tests; no schema or data file changed,
  so no upgrade was needed after the install.
- Exact tool/command and sanitized arguments, including configuration changes:
  `run_odoo_command(env_name="oducustomer-cov", command="sh /tmp/oc/run.sh <slot>
  <store_fname> /oducustomer")`, slots 0–4, partly in parallel (each test transaction
  rolls back).
- Executed / planned / unverified: executed.
- Job/output ID, exit status and observed result: see Verification.
- Failure and corrective action, if any: occasional `Another operation is in progress`
  responses while several agents shared the environment; retried.

## Verification

| Time (UTC) | Check / command | Expected | Observed | Evidence / output ID |
| --- | --- | --- | --- | --- |
| 18:46 | `run_odoo_command`: versions | Odoo 20, PostgreSQL ≥ 16 | Odoo 20.0-20261203, Python 3.12.3, server 16.15 | tool response |
| 18:52 | baseline suite, `-i oducustomer` | all pass | 1 failed, 1 error of 251; 88% | `/tmp/oc/out/odoo.log` |
| 18:59 | existing suite after fixes | all pass, none skipped | 0 failed, 0 errors of 253; 721 of 8977 statements missed | `/tmp/oc/s0/out` |
| 19:42 | suite with 30 new modules | all pass | 0 failed, 0 errors of 476; 64 statements missed | `/tmp/oc/s0/out` |
| 19:58 | final suite, 49 test modules, `sh /tmp/oc/run.sh 0 <store_fname> /oducustomer` | all pass, none skipped | 0 failed, 0 errors of 507; addon without `tests/` and `deploy/`: 16 of 8792 statements missed, 16 of 3176 branches partial | `/tmp/oc/s0/out/odoo.log`, `/tmp/oc/s0/out/cov.txt` |

Not run: the standalone service image, Mailpit delivery, public routes, browser (Hoot or
tour) tests — the image has no Chrome and installing one needs root.

## Final State and Follow-up

- Running/stopped services and deployed revision: environment `oducustomer-cov` stopped
  with `stop_environment` at the end of the session; managed clone at `ab74168`;
  `oducustomer` 20.0.1.65.1 (installed from the side-loaded copy), `sale`, `account` and
  `crm` installed.
- Cleanup of temporary devices, keys, files and test resources: scratch files remain in
  `/tmp/oc` in the container and `/tmp/oc-cov` on the workbench; attachments
  `oc-cov-sync-0` … `oc-cov-sync-4` remain in the scratch database.
- Remaining limitations and unverified behavior: the database role cannot create
  databases, so tests run in the environment database next to the idle server. JavaScript
  tests cannot run here without a browser.
- Follow-up owner/action/date: repository owner — delete the environment with
  `delete_environment(env_name="oducustomer-cov")` once coverage no longer needs to be
  re-measured; approve a Chrome-capable image or package install if JavaScript tests are wanted.
- Related guide and previous/next journal entries:
  [OduCustomer email development, 2026-12-12](2026-12-12-oducustomer-20-email.md).
