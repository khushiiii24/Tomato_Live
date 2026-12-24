"""Exercise the deployed HTTP API with synthetic actors and signed payments."""

import argparse
import asyncio
import hashlib
import hmac
import json
import os
import random
import time
import uuid

import httpx


def signed(o):
    payload = {
        "id": uuid.uuid4().hex,
        "type": "payment.succeeded",
        "data": {"order_id": o["id"], "amount": o["total"]},
    }
    raw = json.dumps(payload).encode()
    ts = str(int(time.time()))
    sig = hmac.new(
        os.environ["WEBHOOK_SECRET"].encode(), ts.encode() + b"." + raw, hashlib.sha256
    ).hexdigest()
    return {
        "content": raw,
        "headers": {
            "Content-Type": "application/json",
            "X-Signature": f"t={ts},v1={sig}",
        },
    }


def body(shop):
    return {
        "restaurant_id": shop["id"],
        "items": [{"item_id": "meal-1", "quantity": 1}],
        "dropoff": {"lat": 12.98, "lng": 77.60},
    }


async def run(args):
    async with httpx.AsyncClient(
        base_url=args.url + "/api/",
        timeout=45,
        transport=httpx.AsyncHTTPTransport(
            retries=3,
            limits=httpx.Limits(
                max_connections=30, max_keepalive_connections=30, keepalive_expiry=15
            ),
        ),
    ) as client:
        sem = asyncio.Semaphore(30)

        async def api(path, actor=None, method="POST", **kwargs):
            headers = kwargs.setdefault("headers", {})
            if actor:
                headers["Authorization"] = "Bearer " + actor["token"]
            for attempt in range(5):
                try:
                    async with sem:
                        response = await client.request(method, path, **kwargs)
                except httpx.TransportError:
                    if attempt == 4:
                        raise
                    await asyncio.sleep(0.25 * 2**attempt)
                    continue
                if attempt and response.status_code == 409:
                    # A lost acknowledgement can leave a committed transition.
                    if path.endswith("/status"):
                        current = await api(path[:-7], actor, "GET")
                        if current["status"] == kwargs["json"]["status"]:
                            return current
                    if (
                        path == "payments/webhook"
                        and response.json()["error"]["code"] == "REPLAY"
                    ):
                        return {}
                response.raise_for_status()
                return response.json()

        near = {"lat": args.lat, "lng": args.lng}
        actors = await api(
            "eval/actors",
            json={
                "riders": args.riders,
                "customers": args.orders,
                "restaurants": 5,
                "near": near,
                "rider_capacity": 2,
            },
        )
        started = time.monotonic()
        ready, assigned, done = {}, {}, set()
        latencies = []

        async def place(i):
            await asyncio.sleep(i * args.seconds / args.orders)
            shop = actors["restaurants"][i % 5]
            o = await api(
                "orders",
                actors["customers"][i],
                json={
                    **body(shop),
                    "dropoff": {
                        "lat": near["lat"] + 0.0084,
                        "lng": near["lng"] + 0.0054,
                    },
                },
                headers={"Idempotency-Key": str(i)},
            )
            await api("payments/webhook", **signed(o))
            oid = o["id"]
            for status in ("ACCEPTED", "READY"):
                if args.walkthrough:
                    await asyncio.sleep(3 if status == "ACCEPTED" else 8)
                ready[oid] = time.monotonic()
                await api(f"orders/{oid}/status", shop, json={"status": status})

        async def drive(r):
            path = "riders/" + r["id"]
            active = {}
            picked = set()
            await asyncio.sleep(random.random())
            ping = 0
            while len(done) < args.orders:
                now = time.monotonic()
                if now - started > args.seconds + 120:
                    raise TimeoutError(f"Only {len(done)} deliveries")
                if now >= ping:
                    await api(
                        path + "/location",
                        r,
                        json=dict(
                            near, lat=near["lat"] + random.uniform(-0.005, 0.005)
                        ),
                    )
                    ping = now + 5
                offers = (await api(path + "/offers", r, "GET"))["offers"]
                for f in offers:
                    oid = f["order_id"]
                    if oid not in ready:
                        continue
                    try:
                        result = await api(
                            path + "/offers/" + f["offer_id"] + "/accept", r
                        )
                    except httpx.HTTPStatusError as exc:
                        if exc.response.status_code == 409 and exc.response.json()[
                            "error"
                        ]["code"] in {"OFFER_EXPIRED", "OFFER_CLOSED"}:
                            continue
                        raise
                    assert result["rider"] == r["id"] and oid not in assigned
                    assigned[oid] = r["id"]
                    latencies.append(time.monotonic() - ready[oid])
                    active[oid] = now
                    assert len(active) <= r["capacity"]
                for oid, when in list(active.items()):
                    if (
                        now - when >= (12 if args.walkthrough else 6)
                        and oid not in picked
                    ):
                        await api(
                            f"orders/{oid}/status", r, json={"status": "PICKED_UP"}
                        )
                        picked.add(oid)
                    if now - when >= (30 if args.walkthrough else 6):
                        await api(
                            f"orders/{oid}/status", r, json={"status": "DELIVERED"}
                        )
                        done.add(oid)
                        del active[oid]
                await asyncio.sleep(args.poll)

        await asyncio.gather(
            *(drive(r) for r in actors["riders"]),
            *(place(i) for i in range(args.orders)),
        )
        print(
            json.dumps(
                {
                    "delivered": len(done),
                    "riders": args.riders,
                    "elapsed": round(time.monotonic() - started, 2),
                    "ready_to_accept_p95": round(
                        sorted(latencies)[int(0.95 * len(latencies))], 2
                    ),
                }
            )
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--poll", type=float, default=1)
    parser.add_argument("--walkthrough", action="store_true")
    parser.add_argument("--lat", type=float, default=12.9716)
    parser.add_argument("--lng", type=float, default=77.5946)
    parser.add_argument("--url", default="http://127.0.0.1:8000")
    parser.add_argument("--riders", type=int, default=100)
    parser.add_argument("--orders", type=int, default=200)
    parser.add_argument("--seconds", type=float, default=60)
    asyncio.run(run(parser.parse_args()))
