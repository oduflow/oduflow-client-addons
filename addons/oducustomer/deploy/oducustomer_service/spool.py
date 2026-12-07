"""Local durable tracking targets, grouped ingress writes and replayable exports."""

import asyncio
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import json
import logging
import sqlite3
import uuid

from aiohttp import web

LOG = logging.getLogger("oducustomer_service")
PIXEL = bytes.fromhex(
    "47494638396101000100800000000000ffffff21f90401000000002c00000000010001000002024401003b"
)


class Store:
    def __init__(self, path):
        self.db = sqlite3.connect(path)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=FULL")
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS target(token TEXT PRIMARY KEY, kind TEXT NOT NULL, destination TEXT);
            CREATE TABLE IF NOT EXISTS pending(token TEXT PRIMARY KEY, hits INTEGER NOT NULL, first_at TEXT NOT NULL, last_at TEXT NOT NULL);
            CREATE INDEX IF NOT EXISTS pending_first ON pending(first_at);
            CREATE TABLE IF NOT EXISTS batch(key TEXT PRIMARY KEY, payload TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS catalog(cursor INTEGER NOT NULL);
            INSERT INTO catalog SELECT 0 WHERE NOT EXISTS (SELECT 1 FROM catalog);
        """)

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

    def pending_events(self):
        # Count accepted GETs, including batches kept until Odoo acknowledges them.
        return self.db.execute("""
            SELECT coalesce((SELECT sum(hits) FROM pending), 0)
                 + coalesce((SELECT sum(json_extract(r.value, '$.hits'))
                             FROM batch b, json_each(b.payload) r), 0)
        """).fetchone()[0]

    def pending_since(self):
        # The outbox holds at most one export wave. Include failed, unacknowledged batches.
        return self.db.execute("""
            SELECT min(stamp) FROM (
                SELECT min(first_at) AS stamp FROM pending
                UNION ALL
                SELECT min(json_extract(r.value, '$.first_at'))
                FROM batch b,json_each(b.payload) r
            )
        """).fetchone()[0]

    def ack(self, key):
        with self.db:
            self.db.execute("DELETE FROM batch WHERE key=?", (key,))


class Spool:
    def __init__(self, path):
        self.executor = ThreadPoolExecutor(max_workers=1)
        self.path = path
        self.queue = asyncio.Queue(maxsize=8192)

    async def start(self):
        self.store = await asyncio.get_running_loop().run_in_executor(
            self.executor, Store, self.path
        )
        self.writer = asyncio.create_task(self._write())

    async def call(self, method, *args):
        return await asyncio.get_running_loop().run_in_executor(
            self.executor, getattr(self.store, method), *args
        )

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
            for (token, kind, _), future in items:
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
