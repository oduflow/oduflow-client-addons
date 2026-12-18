"""Run connector scripts with a rolled-back preview and atomic approved execution.

This guards against agent mistakes, not hostile administrators. Odoo safe_eval
rejects imports and private attributes. Transaction control is rejected both in
bytecode and SQL; a watchdog and statement timeout bound execution. Preview
blocks outbound network access in the script thread. Scripts may use sudo(),
which is disclosed to the dedicated script approver. Every script plan waits
for a member of Approve Scripts, even when its dry run wrote nothing.
"""
import ctypes
import logging
import re
import socket
import threading
import time
import traceback
from types import CodeType

from odoo import Command
from odoo.exceptions import UserError, ValidationError
from odoo.fields import Date, Datetime
from odoo.tools import SQL, float_compare, float_is_zero, float_round
from odoo.tools.safe_eval import _SAFE_OPCODES, assert_valid_codeobj, safe_eval
from odoo.tools.safe_eval import datetime as safe_datetime
from odoo.tools.safe_eval import dateutil as safe_dateutil
from odoo.tools.safe_eval import json as safe_json
from odoo.tools.safe_eval import time as safe_time
from odoo.tools.safe_eval.evaluation import compile_codeobj

_logger = logging.getLogger(__name__)


FORBIDDEN_NAMES = frozenset(
    {
        "commit",
        "rollback",
        "autocommit",
        "cursor",
        "connection",
        "registry",
        "pool",
        "executemany",
        "_cnx",
        "_obj",
        "_cursor",
        "button_immediate_install",
        "button_immediate_upgrade",
        "button_immediate_uninstall",
        "_button_immediate_function",
    }
)


_SQL_COMMENT_RE = re.compile(r"--[^\n]*|/\*.*?\*/", re.DOTALL)
_SQL_TRANSACTION_RE = re.compile(
    r"(?:^|;)\s*(?:"
    r"commit\b|end\b|abort\b|begin\b|start\s+transaction\b|prepare\s+transaction\b"
    r"|rollback\b(?!\s+to\b)|reset\b|discard\b"
    r"|set\s+(?:local\s+|session\s+)?(?:statement_timeout|role|session\s+authorization|transaction)\b"
    r")",
    re.IGNORECASE,
)
# Server functions that change session settings or block the backend: they
# would lift the statement timeout or hold the worker regardless of the watchdog.
_SQL_FORBIDDEN_FUNCTION_RE = re.compile(
    r"\b(?:set_config|pg_sleep\w*|pg_cancel_backend|pg_terminate_backend"
    r"|pg_advisory_lock\w*|pg_advisory_xact_lock\w*|dblink\w*)\s*\(",
    re.IGNORECASE,
)


_WATCHDOG_REPEAT_SECONDS = 1.0
_TRACEBACK_MAX_CHARS = 20000

_STATE = threading.local()
_NETWORK_LOCK = threading.Lock()
_NETWORK_GUARD_INSTALLED = False


class ScriptTimeout(BaseException):
    pass


class ScriptGuardViolation(BaseException):
    pass


class ScriptOutput:
    def __init__(self, limit):
        self.limit = max(0, int(limit))
        self.parts = []
        self.size = 0
        self.truncated = False

    def write(self, text):
        if self.truncated or not text:
            if text:
                self.truncated = True
            return
        room = self.limit - self.size
        if len(text) > room:
            text = text[:room]
            self.truncated = True
        self.parts.append(text)
        self.size += len(text)

    def value(self):
        return "".join(self.parts)


def _query_text(query):
    """SQL text of a query in any form cr.execute accepts, for the guard."""
    if isinstance(query, SQL):
        return query._sql_tuple[0]
    if isinstance(query, bytes):
        return query.decode("utf-8", "replace")
    return query if isinstance(query, str) else str(query)


def _code_names(code_obj):
    names = set(code_obj.co_names) | set(code_obj.co_varnames)
    for const in code_obj.co_consts:
        if isinstance(const, CodeType):
            names |= _code_names(const)
    return names


def check_script(code):
    code_obj = compile_codeobj(code, mode="exec")
    assert_valid_codeobj(_SAFE_OPCODES, code_obj, code)
    names = _code_names(code_obj)
    forbidden = sorted(names & FORBIDDEN_NAMES)
    if forbidden:
        raise NameError(
            "The script uses names that are not allowed in connector scripts: %s. "
            "A script runs in one transaction that the connector commits or rolls back "
            "itself; it cannot commit, roll back, open cursors or install modules."
            % ", ".join(forbidden)
        )
    return {"uses_sudo": "sudo" in names}


class _CursorGuard:
    def __init__(self, cr):
        self.cr = cr
        self.violation = None
        self.installed = False
        self.executing = False

    def _violate(self, message):
        # The first violation wins: a script may swallow the exception, the
        # recorded violation still fails the run.
        self.violation = self.violation or message
        raise ScriptGuardViolation(message)

    def install(self):
        original_execute = self.cr.execute
        self.original_attributes = {
            name: self.cr.__dict__[name]
            for name in ("execute", "rollback", "commit")
            if name in self.cr.__dict__
        }

        def commit():
            self._violate(
                "Committing is not allowed in a connector script: the connector commits "
                "the whole script after it finishes."
            )

        def rollback():
            self._violate(
                "Rolling back is not allowed in a connector script: raise an exception "
                "to discard all changes of the script."
            )

        def execute(query, params=None, log_exceptions=True):
            text = _query_text(query)
            stripped = _SQL_COMMENT_RE.sub(" ", text) if text else ""
            if stripped and _SQL_TRANSACTION_RE.search(stripped):
                self._violate(
                    "Transaction control SQL (COMMIT, ROLLBACK, BEGIN, SET statement_timeout "
                    "and similar) is not allowed in a connector script."
                )
            if stripped and _SQL_FORBIDDEN_FUNCTION_RE.search(stripped):
                self._violate(
                    "Session control and blocking SQL functions (set_config, pg_sleep, "
                    "advisory locks and similar) are not allowed in a connector script."
                )
            self.executing = True
            try:
                return original_execute(query, params, log_exceptions)
            finally:
                self.executing = False

        self.cr.commit = commit
        self.cr.rollback = rollback
        self.cr.execute = execute
        self.installed = True

    def uninstall(self):
        if not self.installed:
            return
        for name in ("execute", "rollback", "commit"):
            if name in self.original_attributes:
                setattr(self.cr, name, self.original_attributes[name])
            else:
                self.cr.__dict__.pop(name, None)
        self.installed = False


class _Watchdog:
    def __init__(self, timeout, cancel=None):
        self.timeout = timeout
        # Cancels the running statement: an asynchronous Python exception is
        # not delivered while the thread waits inside a blocking libpq call.
        self.cancel = cancel
        self.ident = threading.get_ident()
        self.lock = threading.Lock()
        self.done_event = threading.Event()
        self.done = False
        self.fired = False
        self.thread = threading.Thread(
            target=self._run, name="odumcp-script-watchdog", daemon=True
        )

    def _inject(self, exc_type):
        return ctypes.pythonapi.PyThreadState_SetAsyncExc(
            ctypes.c_ulong(self.ident), ctypes.py_object(exc_type) if exc_type else None
        )

    def _run(self):
        if self.done_event.wait(self.timeout):
            return
        while True:
            with self.lock:
                if self.done:
                    return
                self.fired = True
                self._inject(ScriptTimeout)
                if self.cancel:
                    try:
                        self.cancel()
                    except Exception:
                        _logger.warning(
                            "odumcp: could not cancel a script statement", exc_info=True
                        )
            if self.done_event.wait(_WATCHDOG_REPEAT_SECONDS):
                return

    def start(self):
        self.thread.start()

    def stop(self):
        with self.lock:
            self.done = True
            self.done_event.set()
            if self.fired:
                self._inject(None)


def _stop_watchdog(watchdog):
    # A late async ScriptTimeout may land while stopping: retry until stopped.
    while True:
        try:
            watchdog.stop()
            return
        except ScriptTimeout:
            continue


def _check_network(sock, address):
    guard = getattr(_STATE, "network_guard", None)
    if guard is None or sock.family not in (socket.AF_INET, socket.AF_INET6):
        return
    target = address
    if isinstance(address, tuple) and len(address) >= 2:
        target = "%s:%s" % (address[0], address[1])
    guard.append(str(target))
    raise ConnectionRefusedError(
        "Network access is blocked during the dry run of a connector script (%s)." % target
    )


def _install_network_guard():
    global _NETWORK_GUARD_INSTALLED
    with _NETWORK_LOCK:
        if _NETWORK_GUARD_INSTALLED:
            return
        original_connect = socket.socket.connect
        original_connect_ex = socket.socket.connect_ex

        def connect(sock, address):
            _check_network(sock, address)
            return original_connect(sock, address)

        def connect_ex(sock, address):
            _check_network(sock, address)
            return original_connect_ex(sock, address)

        socket.socket.connect = connect
        socket.socket.connect_ex = connect_ex
        _NETWORK_GUARD_INSTALLED = True


def _describe_exception(exc):
    original = exc
    if (
        isinstance(exc, ValueError)
        and exc.__context__ is not None
        and "while evaluating" in str(exc)
    ):
        original = exc.__context__
    message = "%s: %s" % (type(original).__name__, original)
    text = "".join(traceback.format_exception(type(original), original, original.__traceback__))
    if len(text) > _TRACEBACK_MAX_CHARS:
        text = "…\n" + text[-_TRACEBACK_MAX_CHARS:]
    return message[:2000], text


def script_context(env, output):
    def script_print(*args, sep=" ", end="\n"):
        output.write(str(sep).join(str(arg) for arg in args) + str(end))

    return {
        "env": env,
        "print": script_print,
        "Command": Command,
        "UserError": UserError,
        "ValidationError": ValidationError,
        "ValueError": ValueError,
        "KeyError": KeyError,
        "TypeError": TypeError,
        "Date": Date,
        "Datetime": Datetime,
        "datetime": safe_datetime,
        "dateutil": safe_dateutil,
        "json": safe_json,
        "time": safe_time,
        "float_compare": float_compare,
        "float_is_zero": float_is_zero,
        "float_round": float_round,
        "result": None,
    }


def _table_writes(cr):
    cr.execute(
        "SELECT COALESCE(SUM(n_tup_ins + n_tup_upd + n_tup_del), 0) FROM pg_stat_xact_all_tables"
    )
    return cr.fetchone()[0]


def _sequence_values(cr):
    # nextval() is not rolled back: a dry run that advanced a sequence (an
    # ir.sequence document number, for instance) left a gap and is not read-only.
    cr.execute(
        "SELECT schemaname, sequencename, last_value FROM pg_sequences "
        "WHERE schemaname = current_schema()"
    )
    return dict(((schema, name), value) for schema, name, value in cr.fetchall())


def _connection_cancel(cr):
    cnx = getattr(cr, "_cnx", None)
    return getattr(cnx, "cancel", None)


def run_script(env, code, *, timeout, output_limit, dry_run):
    check_script(code)
    cr = env.cr
    output = ScriptOutput(output_limit)
    globals_dict = script_context(env, output)
    blocked = []
    state = "ok"
    error = traceback_text = None
    started = time.monotonic()
    writes_before = writes_after = None
    sequences_before = sequences_after = None

    cr.execute("SHOW statement_timeout")
    previous_timeout = cr.fetchone()[0]
    cr.execute("SET LOCAL statement_timeout = %s", [int(timeout * 1000)])
    if dry_run:
        writes_before = _table_writes(cr)
        sequences_before = _sequence_values(cr)

    guard = _CursorGuard(cr)
    cancel = _connection_cancel(cr)
    watchdog = _Watchdog(
        timeout,
        # Only a statement of the script is cancelled, never a later one.
        cancel=(lambda: guard.executing and cancel()) if cancel else None,
    )
    if dry_run:
        _install_network_guard()
    try:
        try:
            guard.install()
            if dry_run:
                _STATE.network_guard = blocked
            watchdog.start()
            safe_eval(code, globals_dict, mode="exec")

            cr.flush()
        finally:
            _stop_watchdog(watchdog)
        if dry_run:
            writes_after = _table_writes(cr)
            sequences_after = _sequence_values(cr)
    except ScriptTimeout:
        state = "timeout"
    except ScriptGuardViolation as exc:
        state = "failed"
        error, traceback_text = _describe_exception(exc)
    except Exception as exc:
        state = "failed"
        error, traceback_text = _describe_exception(exc)
    finally:
        _STATE.network_guard = None
        guard.uninstall()

    if watchdog.fired:
        state = "timeout"
    if state == "timeout":
        error = "The script did not finish within %s seconds." % timeout
    elif guard.violation and state == "ok":
        state = "failed"
        error = guard.violation
    if state == "ok":
        cr.execute("SET LOCAL statement_timeout = %s", [previous_timeout])
    read_only = bool(
        dry_run
        and state == "ok"
        and writes_after is not None
        and writes_after == writes_before
        and sequences_after == sequences_before
        and not blocked
        and not cr.postcommit._funcs
    )

    return {
        "state": state,
        "output": output.value(),
        "output_truncated": output.truncated,
        "error": error,
        "traceback": traceback_text,
        "result": globals_dict.get("result"),
        "duration_ms": int((time.monotonic() - started) * 1000),
        "blocked_connections": blocked,
        "read_only": read_only,
    }
