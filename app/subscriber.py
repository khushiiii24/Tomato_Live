"""Vercel push subscriber. Only the SQL job decides whether work is due."""

import asyncio
import threading

from vercel.queue import send, subscribe

from . import db
from .worker import tick

_lock = threading.Lock()


async def wake(oid, delay):
    await send("tomato-dispatch", {"oid": oid}, delay=delay)


def process(oid):
    with _lock:
        if db.pool is None:
            db.init()
    with db.transaction() as c:
        c.execute("SELECT id FROM orders WHERE id=%s FOR UPDATE", (oid,))
    tick(oid)
    with db.transaction() as c:
        row = db.one(
            c,
            """SELECT ceil(extract(epoch FROM min(due)-clock_timestamp())) AS delay
                          FROM jobs WHERE oid=%s""",
            oid,
        )
        return row["delay"]


@subscribe(topic="tomato-dispatch", retry_after=2)
async def dispatch_message(payload: dict[str, str]):
    oid = payload["oid"]
    delay = await asyncio.to_thread(process, oid)
    if delay is not None:
        await wake(oid, max(1, int(delay)))
