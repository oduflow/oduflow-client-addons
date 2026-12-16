#!/usr/bin/env python3
"""Measurement-only Odoo launcher: records V8 precise (block) coverage of every ChromeBrowser page run.

Usage:  OC_JSCOV_DIR=<dir> python3 /tmp/oc/jscov/odoo_jscov.py <normal odoo server arguments>

It starts the regular Odoo CLI after wrapping two methods of ``odoo.tests.common.ChromeBrowser``:

* ``navigate_to``: adds ``debug=assets`` to the URL (un-minified bundles, one header per source file) and
  sends ``Profiler.enable`` + ``Profiler.startPreciseCoverage {callCount, detailed}`` before navigating;
* ``_wait_code_ok``: once the page run is over (success signal, failure or timeout) and before the browser
  is closed, sends ``Profiler.takePreciseCoverage`` and stores, for every asset bundle that contains
  files of the measured addon, the V8 function/block ranges and the exact script text V8 executed.
  Compiled Owl templates of the addon (anonymous ``new Function`` scripts) are stored as well.

Nothing is written into the repository or the staged addon copy; output goes to ``$OC_JSCOV_DIR``:
``run-<n>.json`` (one per page run) and ``script-<sha1>.js`` (bundle text). ``report.py`` turns them into
the per-file table.
"""
import hashlib
import json
import logging
import os
import re
import sys
import time
from concurrent.futures import wait as wait_futures
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

OUT = os.environ["OC_JSCOV_DIR"]
ADDON = os.environ.get("OC_JSCOV_ADDON", "oducustomer")
SRC_MARK = f"Filepath: /{ADDON}/static/src/"
HEADER_RE = re.compile(r"\n/\*{5,}\n\*  Filepath: (\S+)\s+\*\n\*  Lines: (\d+)\s+\*\n\*{5,}/\n")
TEMPLATE_RE = re.compile(r'// Template name: "([^"]+)"')
TEMPLATE_BUDGET = 180.0  # seconds spent reading anonymous scripts, per page run
_logger = logging.getLogger("odoo.jscov")
_runs = iter(range(1, 10 ** 6))


def _utf16_offset(text, index):
    """V8 offsets are UTF-16 code units; Python indexes code points."""
    return index + sum(1 for ch in text[:index] if ord(ch) > 0xFFFF)


def _collect(browser, page_url):
    started = time.time()
    coverage = browser._websocket_request("Profiler.takePreciseCoverage", timeout=300)["result"]
    browser._websocket_request("Debugger.enable", timeout=120)
    run = {
        "page_url": page_url,
        "test": browser.test_case.id(),
        "browser_size": browser.test_case.browser_size,
        "scripts_total": len(coverage),
        "bundles": [],
        "templates": [],
        "templates_truncated": 0,
    }
    anonymous = []
    for script in coverage:
        url = script["url"]
        if not url:
            anonymous.append(script)
            continue
        if "/web/assets/" not in url:
            continue
        source = browser._websocket_request(
            "Debugger.getScriptSource", params={"scriptId": script["scriptId"]}, timeout=120
        )["scriptSource"]
        if SRC_MARK not in source:
            continue
        # keep only the functions that overlap the addon's files (plus the script-level function)
        spans = []
        for match in HEADER_RE.finditer(source):
            if match.group(1).startswith(f"/{ADDON}/static/src/"):
                spans.append(match.start())
        low = _utf16_offset(source, min(spans))
        following = [m.start() for m in HEADER_RE.finditer(source, max(spans) + 1)]
        tail = source.find("\n/*******************************************\n*  Templates", max(spans))
        ends = [e for e in (following[0] if following else -1, tail, len(source)) if e > max(spans)]
        high = _utf16_offset(source, min(ends))
        functions = [
            f for f in script["functions"]
            if f["ranges"][0]["startOffset"] < high and f["ranges"][0]["endOffset"] > low
        ]
        digest = hashlib.sha1(source.encode("utf-8", "surrogatepass")).hexdigest()
        path = os.path.join(OUT, f"script-{digest}.js")
        if not os.path.exists(path):
            with open(path, "w", encoding="utf-8", errors="surrogatepass", newline="") as fh:
                fh.write(source)
        run["bundles"].append({"url": url, "source": os.path.basename(path), "functions": functions})

    # Compiled Owl templates: anonymous scripts created by `new Function`, tagged with the template name.
    deadline = time.time() + TEMPLATE_BUDGET
    for start in range(0, len(anonymous), 400):
        if time.time() > deadline:
            run["templates_truncated"] = len(anonymous) - start
            break
        batch = anonymous[start:start + 400]
        futures = [
            browser._websocket_send("Debugger.getScriptSource", params={"scriptId": s["scriptId"]}, with_future=True)
            for s in batch
        ]
        wait_futures(futures, 120)
        for script, future in zip(batch, futures):
            if not future.done() or future.cancelled() or future.exception():
                continue
            source = future.result().get("scriptSource") or ""
            name = TEMPLATE_RE.search(source)
            if name and name.group(1).startswith(f"{ADDON}."):
                run["templates"].append({"name": name.group(1), "source": source, "functions": script["functions"]})
    run["anonymous_scripts"] = len(anonymous)
    run["collect_seconds"] = round(time.time() - started, 1)
    number = next(_runs)
    with open(os.path.join(OUT, f"run-{number}.json"), "w", encoding="utf-8") as fh:
        json.dump(run, fh)
    _logger.info(
        "JSCOV run %s saved: %s bundle(s) with %s files, %s compiled %s templates, %s anonymous scripts, %.1fs (%s)",
        number, len(run["bundles"]), ADDON, len(run["templates"]), ADDON, len(anonymous),
        run["collect_seconds"], browser.test_case.id(),
    )


def install():
    from odoo.tests import common

    browser_class = common.ChromeBrowser
    navigate_to = browser_class.navigate_to
    wait_code_ok = browser_class._wait_code_ok

    def navigate_with_coverage(self, url, wait_stop=False):
        parts = urlsplit(url)
        query = parse_qsl(parts.query, keep_blank_values=True)
        if not any(key == "debug" for key, _ in query):
            # hoot flags such as `headless` have no value: keep them bare
            extra = "debug=assets"
            url = urlunsplit(parts._replace(query=f"{parts.query}&{extra}" if parts.query else extra))
        self._jscov_url = url
        try:
            self._websocket_request("Profiler.enable")
            self._websocket_request(
                "Profiler.startPreciseCoverage",
                params={"callCount": True, "detailed": True, "allowTriggeredUpdates": False},
            )
            self._jscov_started = True
        except Exception:  # noqa: BLE001
            _logger.exception("JSCOV could not start precise coverage")
        return navigate_to(self, url, wait_stop=wait_stop)

    def wait_with_coverage(self, code, timeout, error_checker=None):
        try:
            return wait_code_ok(self, code, timeout, error_checker=error_checker)
        finally:
            if getattr(self, "_jscov_started", False):
                self._jscov_started = False
                try:
                    _collect(self, getattr(self, "_jscov_url", ""))
                except Exception:  # noqa: BLE001
                    _logger.exception("JSCOV collection failed")

    browser_class.navigate_to = navigate_with_coverage
    browser_class._wait_code_ok = wait_with_coverage
    _logger.info("JSCOV hooks installed, output in %s", OUT)


def main():
    import odoo.cli
    from odoo.service import server

    start = server.start

    def start_with_hooks(*args, **kwargs):
        install()
        return start(*args, **kwargs)

    server.start = start_with_hooks
    sys.argv[0] = "odoo"
    odoo.cli.main()


if __name__ == "__main__":
    os.makedirs(OUT, exist_ok=True)
    main()
