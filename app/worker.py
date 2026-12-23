import logging
import os
import time
from pathlib import Path

from . import db
from .db import one, transaction, uid
from .domain import distance, enqueue, order, release

RADIUS = float(os.getenv("RADIUS_KM", "5"))
SURGE = int(os.getenv("SURGE_THRESHOLD", "20"))


def candidates(c, shop, radius, o):
    area = "l.lat BETWEEN %(lat)s-%(span)s AND %(lat)s+%(span)s"
    if db.geo:
        area = """ST_DWithin(ST_SetSRID(ST_MakePoint(l.lng,l.lat),4326)::geography,
                   ST_SetSRID(ST_MakePoint(%(lng)s,%(lat)s),4326)::geography,%(meters)s)"""
    c.execute(
        f"""SELECT l.*,a.active FROM locations l JOIN actors a ON a.id=l.rider
        WHERE {area} AND (SELECT owner_id FROM demo_members WHERE actor=a.id)
          IS NOT DISTINCT FROM (SELECT owner_id FROM demo_members WHERE actor=%(restaurant)s)
        AND l.seen>clock_timestamp()-interval '60 seconds'
        AND a.active+a.reserved<a.capacity
        AND NOT EXISTS (SELECT 1 FROM offers f WHERE f.rider=a.id AND f.oid=%(oid)s AND f.cycle=%(cycle)s)
        """,
        dict(
            shop,
            restaurant=o["restaurant"],
            span=radius / 110,
            meters=radius * 1000,
            oid=o["id"],
            cycle=o["cycle"],
        ),
    )
    rows = [(distance(shop, l), l["rider"]) for l in c.fetchall()]
    return sorted(pair for pair in rows if pair[0] <= radius)


def dispatch(c, o):
    shop = one(c, "SELECT * FROM actors WHERE id=%s", o["restaurant"])
    surge = (
        one(c, "SELECT count(*) n FROM orders WHERE status='READY' AND rider IS NULL")[
            "n"
        ]
        >= SURGE
    )
    for _, rid in candidates(c, shop, RADIUS * (2 if surge else 1), o):
        rider = one(c, "SELECT * FROM actors WHERE id=%s FOR UPDATE", rid)
        if rider["active"] + rider["reserved"] >= rider["capacity"]:
            continue
        fresh = one(
            c,
            "SELECT 1 FROM locations WHERE rider=%s AND seen>clock_timestamp()-interval '60 seconds'",
            rid,
        )
        if not fresh:
            continue
        # Bundle compatible drops from a single pickup in a nearest-drop-first route.
        other = one(
            c,
            """SELECT * FROM orders WHERE rider=%s AND status='READY'
                          AND restaurant=%s LIMIT 1""",
            rid,
            o["restaurant"],
        )
        batch = bool(other and rider["active"] == 1 and distance(other, o) <= 1.5)
        fid = uid()
        c.execute("UPDATE actors SET reserved=reserved+1 WHERE id=%s", (rid,))
        f = one(
            c,
            """INSERT INTO offers(id,oid,rider,cycle,batch,surge)
                     VALUES(%s,%s,%s,%s,%s,%s) RETURNING expires""",
            fid,
            o["id"],
            rid,
            o["cycle"],
            batch,
            surge,
        )
        c.execute(
            "INSERT INTO jobs(oid,offer,due) VALUES(%s,%s,%s)",
            (o["id"], fid, f["expires"]),
        )
        return
    c.execute("UPDATE orders SET cycle=cycle+1 WHERE id=%s", (o["id"],))
    # Back off abandoned searches to limit serverless wakeups.
    delay = 2 if o["cycle"] < 30 else min(60, 2 ** min(6, o["cycle"] // 15))
    enqueue(c, o["id"], delay)


def tick(oid=None):
    with transaction() as c:
        j = one(
            c,
            """SELECT * FROM jobs WHERE due<=clock_timestamp()
                     AND (%s::text IS NULL OR oid=%s) ORDER BY due,id LIMIT 1 FOR UPDATE SKIP LOCKED""",
            oid,
            oid,
        )
        if not j:
            return False
        c.execute("SAVEPOINT work")
        try:
            o = order(c, j["oid"], True)
            if o["status"] == "READY" and not o["rider"]:
                if j["offer"]:
                    f = one(
                        c, "SELECT * FROM offers WHERE id=%s FOR UPDATE", j["offer"]
                    )
                    release(c, f)
                elif not one(
                    c, "SELECT 1 FROM offers WHERE oid=%s AND state='pending'", o["id"]
                ):
                    dispatch(c, o)
            c.execute("DELETE FROM jobs WHERE id=%s", (j["id"],))
        except Exception:
            logging.getLogger(__name__).exception("Job %s failed", j["id"])
            c.execute("ROLLBACK TO work")
            c.execute(
                """UPDATE jobs SET attempts=attempts+1,
                         due=clock_timestamp()+least(attempts+1,30)*interval '1 second' WHERE id=%s""",
                (j["id"],),
            )
        return True


if __name__ == "__main__":
    db.init()
    heartbeat = os.getenv("WORKER_HEARTBEAT")
    next_update = 0
    while True:
        processed = tick()
        if heartbeat and time.monotonic() >= next_update:
            Path(heartbeat).touch()
            next_update = time.monotonic() + 5
        if not processed:
            time.sleep(0.15)
