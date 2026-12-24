"""Verify two distinct public sessions without logging their tokens."""

import os
import uuid

import httpx

from scripts.simulate import body


def check():
    with httpx.Client(
        base_url=os.environ["BASE_URL"], timeout=30, follow_redirects=True
    ) as c:
        page = c.get("/", headers={"Accept": "text/html"}).raise_for_status()
        assert page.url.path == "/dashboard" and "Tomato Live" in page.text
        a, b = [c.post("/demo/start").raise_for_status().json() for _ in range(2)]

        def auth(session):
            return {"Authorization": "Bearer " + session["customers"][0]["token"]}

        for session in (a, b):
            feed = c.get("/demo/feed", headers=auth(session)).raise_for_status().json()
            assert {x["id"] for x in feed["riders"]} == {
                x["id"] for x in session["riders"]
            }
            assert not feed["orders"]
        payload = body(a["restaurants"][0])

        def create(session):
            return c.post(
                "/api/orders",
                json=payload,
                headers={**auth(session), "Idempotency-Key": uuid.uuid4().hex},
            )

        assert create(b).status_code == 422
        oid = create(a).raise_for_status().json()["id"]
        assert (
            c.get("/demo/feed", params={"oid": oid}, headers=auth(b)).status_code == 403
        )
        assert c.post("/demo/pay/" + oid, headers=auth(b)).status_code == 403
        c.post("/demo/pay/" + oid, headers=auth(a)).raise_for_status()
        c.post(
            "/api/orders/" + oid + "/status",
            json={"status": "CANCELLED"},
            headers=auth(a),
        ).raise_for_status()
        print(
            "Dashboard redirect, separate riders, order ownership, payment isolation and cancellation passed"
        )


if __name__ == "__main__":
    check()
