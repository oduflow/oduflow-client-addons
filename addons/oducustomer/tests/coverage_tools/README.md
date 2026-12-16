# OduCustomer coverage measurement scripts

These are the scripts that produced the Python and JavaScript coverage numbers
for `oducustomer` on 2026-12-15 and 2026-12-16. They are kept as a record of the
method and as a starting point for the next measurement. Odoo does not load this
directory: it has no `__init__.py` and no `test_*.py` modules.

They are committed unchanged from the measurement run, so they still contain
values of the environment they ran in, which has since been deleted:

- database and filestore name `oduflow_1_oducustomer-cov`;
- scratch paths under `/tmp/oc` inside the Odoo container (`/tmp/oc/s<slot>`,
  `/tmp/oc/bin/chromium`, `/tmp/oc/pylib`, `/tmp/oc/jscov`);
- PostgreSQL connection values read from the container's `HOST`, `USER`,
  `PASSWORD` and `PORT` variables.

Adjust these before running the scripts anywhere else. The environment setup
(coverage.py, Chrome for Testing and its shared libraries, `websocket-client`,
the `report.url` setting) is described in
[the 2026-12-15 journal entry](../../../../log/2026-12-15-mirage-dev-oducustomer-cov.md) and
[the 2026-12-16 journal entry](../../../../log/2026-12-16-mirage-dev-oducustomer-cov.md).

| File | Purpose |
|---|---|
| `run.sh` | Runs the Odoo test suite for a tag under coverage.py (statements and branches) and prints the report total. |
| `runjs.sh` | Runs the Hoot suites in headless Chrome through Odoo's `WebSuite` and `MobileWebSuite` runners. |
| `jscov.sh` | Runs the desktop Hoot suite once with V8 precise coverage and prints the per-file table. |
| `odoo_jscov.py` | Odoo launcher that wraps `ChromeBrowser` to start and collect V8 precise coverage. |
| `report.py` | Maps the V8 ranges of the un-minified asset bundle back to source lines of `static/src/**/*.js`. |

Each shell script takes a slot number and the filestore name of an uploaded
tarball of `addons/oducustomer`; see the usage comment at the top of each file.

JavaScript coverage counts lines and functions, not branches. Owl template lines
and SCSS are not measured.
