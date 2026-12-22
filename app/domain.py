import json
import math
from pathlib import Path

from fastapi import HTTPException

from .db import one

TRACKS = json.loads(Path(__file__).with_name("tracks.json").read_text())


def road_estimate(loc, order):
    """Match a demo drop and GPS point to a routed segment, excluding unrelated trips."""
    for track in TRACKS[::2]:
        pts = track["points"]
        if pts[-1] != [order["lat"], order["lng"]]:
            continue
        i = min(
            range(len(pts)),
            key=lambda j: (pts[j][0] - loc["lat"]) ** 2 + (pts[j][1] - loc["lng"]) ** 2,
        )
        if distance(loc, {"lat": pts[i][0], "lng": pts[i][1]}) > 0.025:
            return None
        return sum(track["seconds"][i:]), round(sum(track["meters"][i:]))
    return None


def require(ok, message, code=409):
    if not ok:
        raise HTTPException(code, message)


def distance(a, b):
    x, y = math.radians(a["lat"]), math.radians(b["lat"])
    d = math.radians(a["lng"] - b["lng"])
    h = math.sin((x - y) / 2) ** 2 + math.cos(x) * math.cos(y) * math.sin(d / 2) ** 2
    return 12742 * math.asin(min(1, math.sqrt(h)))


def order(c, oid, lock=False):
    row = one(
        c, "SELECT * FROM orders WHERE id=%s" + (" FOR UPDATE" if lock else ""), oid
    )
    require(row, "ORDER_NOT_FOUND", 404)
    return row


def snapshot(c, o):
    result = {k: o[k] for k in ("id", "status", "total", "paid", "rider")}
    result.update(location=None, eta_minutes=None, stale=False)
    if o["rider"] and o["status"] in ("READY", "PICKED_UP"):
        loc = one(
            c,
            """SELECT lat,lng,seen,seen<=clock_timestamp()-interval '60 seconds' stale
                        FROM locations WHERE rider=%s""",
            o["rider"],
        )
        if not loc or loc["stale"]:
            result["stale"] = True
        else:
            result["location"] = {
                "lat": loc["lat"],
                "lng": loc["lng"],
                "seen": loc["seen"].isoformat(),
            }
            minutes = distance(loc, o) * 3.9
            estimate = road_estimate(loc, o)
            if o["status"] == "READY":
                shop = one(c, "SELECT * FROM actors WHERE id=%s", o["restaurant"])
                minutes = (distance(loc, shop) + distance(shop, o)) * 3.9 + 2
                estimate = road_estimate(shop, o)
                if estimate:
                    approach = road_estimate_return(loc)
                    if approach:
                        estimate = (
                            estimate[0] + approach[0] + 120,
                            estimate[1] + approach[1],
                        )
                    else:
                        estimate = None
            if estimate:
                minutes = estimate[0] / 60
                result.update(eta_source="OSRM", remaining_meters=estimate[1])
            result["eta_minutes"] = (
                0 if estimate and estimate[1] == 0 else max(1, math.ceil(minutes))
            )
    return result


def road_estimate_return(loc):
    for track in TRACKS[1::2]:
        for index, point in enumerate(track["points"]):
            if point == [loc["lat"], loc["lng"]]:
                return sum(track["seconds"][index:]), round(
                    sum(track["meters"][index:])
                )
    return None


def emit(c, oid):
    data = snapshot(c, order(c, oid))
    c.execute("INSERT INTO events(oid,data) VALUES(%s,%s)", (oid, json.dumps(data)))
    return data


def enqueue(c, oid, delay=0):
    c.execute(
        "INSERT INTO jobs(oid,due) VALUES(%s,clock_timestamp()+%s*interval '1 second')",
        (oid, delay),
    )


def release(c, offer, state="expired"):
    c.execute(
        "UPDATE offers SET state=%s WHERE id=%s AND state='pending'",
        (state, offer["id"]),
    )
    if c.rowcount:
        c.execute(
            "UPDATE actors SET reserved=reserved-1 WHERE id=%s", (offer["rider"],)
        )
        if state == "expired":
            enqueue(c, offer["oid"])


def accept(c, rid, fid):
    ref = one(c, "SELECT oid FROM offers WHERE id=%s AND rider=%s", fid, rid)
    require(ref, "OFFER_NOT_FOUND", 404)
    o = order(c, ref["oid"], True)
    f = one(c, "SELECT * FROM offers WHERE id=%s FOR UPDATE", fid)
    if f["state"] == "accepted":
        return snapshot(c, o)
    require(
        f["state"] == "pending" and o["status"] == "READY" and not o["rider"],
        "OFFER_CLOSED",
    )
    one(c, "SELECT id FROM actors WHERE id=%s FOR UPDATE", rid)
    valid = one(
        c,
        """SELECT %s>clock_timestamp() AND seen>clock_timestamp()-interval '60 seconds' ok
                      FROM locations WHERE rider=%s""",
        f["expires"],
        rid,
    )
    if not valid or not valid["ok"]:
        release(c, f)
        return None
    c.execute(
        "UPDATE actors SET reserved=reserved-1,active=active+1 WHERE id=%s", (rid,)
    )
    c.execute("UPDATE offers SET state='accepted' WHERE id=%s", (fid,))
    c.execute("UPDATE orders SET rider=%s WHERE id=%s", (rid, o["id"]))
    return emit(c, o["id"])
