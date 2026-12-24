"""Run against the default isolated Compose fixture, away from the load-test city."""

import os
import time
import uuid

import httpx

from scripts.simulate import signed


def check():
    near = {"lat": 19.07, "lng": 72.88}
    far = {"lat": 19.135, "lng": 72.88}
    with httpx.Client(
        base_url=os.getenv("BASE_URL", "http://127.0.0.1:8000") + "/api/",
        timeout=60,
        transport=httpx.HTTPTransport(retries=3),
    ) as client:

        def request(path, actor=None, body=None, **kwargs):
            if actor:
                kwargs.setdefault("headers", {})["Authorization"] = (
                    "Bearer " + actor["token"]
                )
            res = client.request(
                "POST" if body is not None or "content" in kwargs else "GET",
                path,
                json=body,
                **kwargs,
            )
            return res.raise_for_status().json()

        actors = request(
            "eval/actors",
            body={
                "riders": 1,
                "restaurants": 1,
                "customers": 1,
                "near": near,
                "rider_capacity": 2,
            },
        )
        r, shop, buyer = [actors[k][0] for k in ("riders", "restaurants", "customers")]
        path = "riders/" + r["id"]
        request(path + "/location", r, far)
        ids = set()

        def place():
            o = request(
                "orders",
                buyer,
                {
                    "restaurant_id": shop["id"],
                    "items": [{"item_id": "meal-1", "quantity": 1}],
                    "dropoff": near,
                },
                headers={"Idempotency-Key": uuid.uuid4().hex},
            )
            ids.add(o["id"])
            request("payments/webhook", **signed(o))
            for state in ("ACCEPTED", "READY"):
                request("orders/" + o["id"] + "/status", shop, {"status": state})

        def accept():
            deadline = time.monotonic() + 10
            while time.monotonic() < deadline:
                for f in request(path + "/offers", r)["offers"]:
                    assert f["order_id"] in ids
                    return request(
                        path + "/offers/" + f["offer_id"] + "/accept", r, {}
                    )["id"]
                time.sleep(0.2)
            raise TimeoutError("Offer not received")

        try:
            place()
            time.sleep(2.5)
            assert not request(path + "/offers", r)["offers"]
            for _ in range(19):
                place()
            first = accept()
            print("Surge verified at 20 ready orders, rider 7.2 km away")
            request(path + "/location", r, near)
            second = accept()
            stops = request(path + "/route", r)["stops"]
            assert len(stops) == 3 and set(stops[0]["orders"]) == {first, second}
            print("Two orders grouped at one pickup with two drops")
        finally:
            for oid in ids:
                request(f"orders/{oid}/status", shop, {"status": "CANCELLED"})
        assert not request(path + "/route", r)["stops"]
        print("All demo orders cancelled, route cleared")


if __name__ == "__main__":
    check()
