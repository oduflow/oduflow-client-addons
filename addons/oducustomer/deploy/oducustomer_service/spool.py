"""Local durable tracking targets, grouped ingress writes and replayable exports."""

import asyncio
from collections import defaultdict, deque
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import json
import logging
import sqlite3
import time
import uuid

from aiohttp import web

from signup import SignupStore, SCHEMA
from identify_contract import fingerprint

LOG = logging.getLogger("oducustomer_service")
PIXEL = bytes.fromhex(
    "47494638396101000100800000000000ffffff21f90401000000002c00000000010001000002024401003b"
)


class Store(SignupStore):
    def __init__(self, path):
        self.db = sqlite3.connect(path)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=FULL")
        self.db.executescript(SCHEMA)
        if not any(row[1] == "language" for row in self.db.execute("PRAGMA table_info(signup)")):
            self.db.execute("ALTER TABLE signup ADD COLUMN language TEXT NOT NULL DEFAULT 'en'")
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS identify_keys(
                actor TEXT NOT NULL, request_key TEXT NOT NULL, digest TEXT NOT NULL,
                PRIMARY KEY(actor,request_key));
            CREATE TABLE IF NOT EXISTS ingress(
                receipt TEXT PRIMARY KEY, actor TEXT NOT NULL, scope TEXT NOT NULL, request_key TEXT NOT NULL,
                body TEXT NOT NULL, received TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'queued',
                result TEXT, completed INTEGER, UNIQUE(actor,scope,request_key));
            CREATE INDEX IF NOT EXISTS ingress_queued_event_time ON ingress(received)
                WHERE status='queued' AND scope='events';
            CREATE INDEX IF NOT EXISTS ingress_waiting_metrics
                ON ingress(json_extract(body, '$.name'), received)
                WHERE scope='events' AND status='queued';
            CREATE INDEX IF NOT EXISTS ingress_applied_metrics
                ON ingress(completed, json_extract(body, '$.name'))
                WHERE scope='events' AND status='applied';
            CREATE INDEX IF NOT EXISTS ingress_status ON ingress(status);
            CREATE INDEX IF NOT EXISTS ingress_completed ON ingress(completed) WHERE completed IS NOT NULL;
            CREATE TABLE IF NOT EXISTS target(token TEXT PRIMARY KEY, kind TEXT NOT NULL, destination TEXT);
            CREATE TABLE IF NOT EXISTS pending(token TEXT PRIMARY KEY, hits INTEGER NOT NULL, first_at TEXT NOT NULL, last_at TEXT NOT NULL);
            CREATE INDEX IF NOT EXISTS pending_first ON pending(first_at);
            CREATE TABLE IF NOT EXISTS batch(key TEXT PRIMARY KEY, payload TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS confirmed(second INTEGER PRIMARY KEY, hits INTEGER NOT NULL);
            CREATE TABLE IF NOT EXISTS catalog(cursor INTEGER NOT NULL);
            INSERT INTO catalog SELECT 0 WHERE NOT EXISTS (SELECT 1 FROM catalog);
        """)

    def admit(self, actor, scope, key, body):
        payload = json.dumps(
            body, separators=(",", ":"), sort_keys=True, allow_nan=False
        )
        with self.db:
            if scope == "identify":
                digest = fingerprint(body)
                prior = self.db.execute(
                    "SELECT digest FROM identify_keys WHERE actor=? AND request_key=?", (actor, key)
                ).fetchone()
                if prior and prior[0] != digest:
                    return 409, None
            row = self.db.execute(
                "SELECT receipt,body FROM ingress WHERE actor=? AND scope=? AND request_key=?",
                (actor, scope, key),
            ).fetchone()
            if row:
                if row[1] != payload:
                    return 409, None
                receipt = self.receipt(actor, row[0])
                return (409, None) if receipt["status"] == "conflict" else (200, receipt)
            if (
                self.db.execute(
                    "SELECT count(*) FROM ingress WHERE status='queued'"
                ).fetchone()[0]
                >= 10000
            ):
                return 503, None
            if scope == "identify":
                self.db.execute(
                    "INSERT OR IGNORE INTO identify_keys(actor,request_key,digest) VALUES(?,?,?)",
                    (actor, key, digest),
                )
            receipt = uuid.uuid4().hex
            received = (
                datetime.now(timezone.utc)
                .replace(tzinfo=None)
                .isoformat(timespec="microseconds")
            )
            self.db.execute(
                "INSERT INTO ingress(receipt,actor,scope,request_key,body,received) VALUES(?,?,?,?,?,?)",
                (receipt, actor, scope, key, payload, received),
            )
        return 202, {"id": receipt, "status": "queued"}

    def receipt(self, actor, receipt):
        row = self.db.execute(
            "SELECT status,result FROM ingress WHERE actor=? AND receipt=?",
            (actor, receipt),
        ).fetchone()
        if row:
            result = {"id": receipt, "status": row[0]}
            if row[1] is not None:
                result["result"] = json.loads(row[1])
            return result

    def ingress_batches(self, connections, held=()):
        # A held integration keeps its own order. It must not stall the others.
        skip = f" AND actor NOT IN ({','.join('?' * len(held))})" if held else ""
        rows = self.db.execute(
            "SELECT receipt,actor,scope,body,received FROM ingress "
            f"WHERE status='queued'{skip} ORDER BY rowid LIMIT ?", (*held, 32 * connections)
        ).fetchall()
        if not rows:
            return []
        actor, scope = rows[0][1:3]
        batches = []
        prior_profiles = set()
        for start in range(0, len(rows), 32):
            batch = []
            profiles = set()
            for receipt, owner, kind, payload, received in rows[start:start + 32]:
                if (owner, kind) != (actor, scope):
                    break
                body = json.loads(payload)
                profile = body.get("profile_external_id")
                if profile in prior_profiles:
                    break
                profiles.add(profile)
                batch.append(dict(id=receipt, body=body, received=received))
            if batch:
                batches.append((actor, scope, batch))
            # Only independent contact events may overtake another RPC.
            if len(batch) < 32 or scope != "events":
                break
            prior_profiles.update(profiles)
        return batches

    def finish_ingress(self, results):
        with self.db:
            self.db.executemany(
                "UPDATE ingress SET status=?,result=?,completed=unixepoch() WHERE receipt=? AND status='queued'",
                [(r["status"], json.dumps(r["result"]), r["id"]) for r in results],
            )
            self.db.execute("DELETE FROM ingress WHERE completed < unixepoch()-604800")

    def cursor(self):
        return self.db.execute("SELECT cursor FROM catalog").fetchone()[0]

    def register(self, targets, advance=False):
        with self.db:
            self.db.executemany(
                "INSERT OR IGNORE INTO target VALUES(?,?,?)",
                ((t["token"], t["kind"], t["destination"] or "") for t in targets),
            )
            if advance and targets:
                self.db.execute("UPDATE catalog SET cursor=?", (targets[-1]["id"],))

    def capture(self, requests):
        grouped = defaultdict(list)
        for token, kind, at in requests:
            grouped[(token, kind)].append(at)
        results = {}
        with self.db:
            for (token, kind), times in grouped.items():
                target = self.db.execute(
                    "SELECT destination FROM target WHERE token=? AND kind=?",
                    (token, kind),
                ).fetchone()
                results[(token, kind)] = target
                hits = [at for at in times if at]
                if target and hits:
                    self.db.execute(
                        """INSERT INTO pending VALUES(?,?,?,?)
                        ON CONFLICT(token) DO UPDATE SET hits=hits+excluded.hits,
                        first_at=min(first_at,excluded.first_at),last_at=max(last_at,excluded.last_at)""",
                        (token, len(hits), min(hits), max(hits)),
                    )
        return results

    def batches(self, limit, size):
        with self.db:
            result = [
                (key, json.loads(data))
                for key, data in self.db.execute(
                    "SELECT key,payload FROM batch ORDER BY rowid LIMIT ?", (limit,)
                )
            ]
            while len(result) < limit:
                rows = self.db.execute(
                    "SELECT token,hits,first_at,last_at FROM pending ORDER BY rowid LIMIT ?",
                    (size,),
                ).fetchall()
                if not rows:
                    break
                key = str(uuid.uuid4())
                payload = [
                    dict(zip(("token", "hits", "first_at", "last_at"), row))
                    for row in rows
                ]
                self.db.execute(
                    "INSERT INTO batch VALUES(?,?)", (key, json.dumps(payload))
                )
                self.db.executemany(
                    "DELETE FROM pending WHERE token=?", ((row[0],) for row in rows)
                )
                result.append((key, payload))
        return result

    def queue_report(self, include_ingress=False):
        now = time.time()
        second = int(now)
        hits, oldest, confirmed = self.db.execute(
            """
            WITH sources AS (
                SELECT sum(hits) AS hits, min(first_at) AS oldest FROM pending
                UNION ALL
                SELECT sum(json_extract(r.value, '$.hits')), min(json_extract(r.value, '$.first_at'))
                FROM batch b, json_each(b.payload) r
            )
            SELECT coalesce(sum(hits), 0), min(oldest),
                   (SELECT coalesce(sum(hits), 0) FROM confirmed WHERE second > ? AND second <= ?)
            FROM sources
        """,
            (second - 60, second),
        ).fetchone()
        def age(stamp):
            if stamp is None:
                return None
            captured = datetime.fromisoformat(stamp).replace(tzinfo=timezone.utc)
            return max(0, int(now - captured.timestamp()))

        report = dict(
            pending_events=hits, oldest_age_seconds=age(oldest), confirmed_per_minute=confirmed
        )
        if include_ingress:
            # One local read on the serialized spool executor. Both indexes cover
            # the report so sampling never needs to load queued event payloads.
            waiting, first, purchases, first_purchase, applied, bought = self.db.execute(
                """
                WITH waiting AS (
                    SELECT count(*), min(received),
                           count(*) FILTER (WHERE json_extract(body, '$.name')='purchase'),
                           min(received) FILTER (WHERE json_extract(body, '$.name')='purchase')
                      FROM ingress INDEXED BY ingress_waiting_metrics
                     WHERE scope='events' AND status='queued'
                ), applied AS (
                    SELECT count(*), count(*) FILTER (WHERE json_extract(body, '$.name')='purchase')
                      FROM ingress INDEXED BY ingress_applied_metrics
                     WHERE scope='events' AND status='applied' AND completed > ? AND completed <= ?
                )
                SELECT * FROM waiting CROSS JOIN applied
                """, (second - 60, second),
            ).fetchone()
            report["ingress_metrics"] = {
                "events": dict(pending=waiting, age=age(first), confirmed=applied),
                "purchases": dict(pending=purchases, age=age(first_purchase), confirmed=bought),
            }
        return report

    def pending_times(self):
        # Pending and unacknowledged exports are two parts of the tracking queue.
        return self.db.execute("""
            SELECT (SELECT min(stamp) FROM (
                       SELECT min(first_at) AS stamp FROM pending
                       UNION ALL
                       SELECT min(json_extract(r.value, '$.first_at'))
                         FROM batch b,json_each(b.payload) r)),
                   (SELECT min(received) FROM ingress WHERE status='queued' AND scope='events')
        """).fetchone()

    def ack(self, key):
        with self.db:
            second = int(time.time())
            self.db.execute("DELETE FROM confirmed WHERE second <= ?", (second - 60,))
            # Count a batch only when its durable outbox entry is retired.
            self.db.execute(
                """
                INSERT INTO confirmed(second,hits)
                SELECT ?, sum(json_extract(r.value, '$.hits'))
                FROM batch b, json_each(b.payload) r WHERE b.key=? GROUP BY b.key
                ON CONFLICT(second) DO UPDATE SET hits=hits+excluded.hits
            """,
                (second, key),
            )
            self.db.execute("DELETE FROM batch WHERE key=?", (key,))


class Spool:
    def __init__(self, path):
        self.executor = ThreadPoolExecutor(max_workers=1)
        self.path = path
        self.queue = asyncio.Queue(maxsize=8192)
        self.buffered_hits = deque()

    async def start(self):
        self.store = await asyncio.get_running_loop().run_in_executor(
            self.executor, Store, self.path
        )
        self.writer = asyncio.create_task(self._write())

    async def call(self, method, *args):
        return await asyncio.get_running_loop().run_in_executor(
            self.executor, getattr(self.store, method), *args
        )

    async def wait_cutoffs(self, split):
        # The deadline must precede the observation. A hit can already have an
        # ingress timestamp while the writer is still collecting its SQLite batch.
        observed = datetime.now(timezone.utc).replace(tzinfo=None).isoformat(timespec="microseconds")
        oldest_buffered = self.buffered_hits[0] if self.buffered_hits else observed
        tracking, events = await self.call("pending_times")
        events_before = min(observed, events or observed)
        combined = min(events_before, oldest_buffered, tracking or observed)
        result = {"tracking_pending_since": combined}
        if split:
            result["events_safe_before"] = events_before
        return result

    async def close(self):
        await self.queue.join()
        self.writer.cancel()
        await asyncio.gather(self.writer, return_exceptions=True)
        await asyncio.get_running_loop().run_in_executor(
            self.executor, self.store.db.close
        )
        self.executor.shutdown()

    async def _write(self):
        while True:
            items = [await self.queue.get()]
            await asyncio.sleep(0.005)
            while len(items) < 1024 and not self.queue.empty():
                items.append(self.queue.get_nowait())
            try:
                results = await self.call("capture", [entry for entry, _ in items])
            except sqlite3.Error:
                LOG.exception("Tracking spool write failed")
                results = None
            for (token, kind, at), future in items:
                if at:
                    self.buffered_hits.popleft()
                if not future.done():
                    if results is None:
                        future.set_exception(web.HTTPServiceUnavailable())
                    else:
                        future.set_result(results[(token, kind)])
                self.queue.task_done()

    async def track(self, request):
        kind = request.match_info["kind"]
        token = request.match_info["token"]
        at = (
            datetime.now(timezone.utc)
            .replace(tzinfo=None)
            .isoformat(timespec="microseconds")
            if request.method == "GET"
            else None
        )
        future = asyncio.get_running_loop().create_future()
        try:
            self.queue.put_nowait(((token, kind, at), future))
        except asyncio.QueueFull:
            raise web.HTTPServiceUnavailable(headers={"Retry-After": "1"}) from None
        if at:
            self.buffered_hits.append(at)
        target = await future
        if target is None:
            raise web.HTTPNotFound()
        headers = {
            "Cache-Control": "no-store, max-age=0",
            "Referrer-Policy": "no-referrer",
        }
        if kind == "open":
            return web.Response(body=PIXEL, content_type="image/gif", headers=headers)
        return web.Response(status=302, headers={**headers, "Location": target[0]})
