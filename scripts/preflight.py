"""Black-box checks. Run only in a disposable evaluation environment."""

import os
import uuid

import httpx

from scripts.simulate import body, signed


def check():
    base = os.getenv("BASE_URL", "http://127.0.0.1:8000").rstrip("/")
    expected = os.getenv("EXPECT_AI_MODE", "ollama")
    with httpx.Client(base_url=base, timeout=90) as c:
        spec = c.get("/openapi.json").raise_for_status().json()["paths"]
        required = {
            "post": [
                "eval/actors",
                "orders",
                "orders/{id}/status",
                "riders/{id}/location",
                "riders/{id}/offers/{offerId}/accept",
                "payments/webhook",
                "support/ask",
            ],
            "get": [
                "orders/{id}",
                "orders/{id}/track",
                "riders/{id}/offers",
                "riders/{id}/route",
            ],
        }
        for method, paths in required.items():
            for path in paths:
                assert method in spec["/api/" + path], path
        assert c.get("/docs").status_code == 200
        assert c.get("/studio/feed").status_code == 404
        assert c.post("/studio/start").status_code == 404
        print("Swagger contract and studio isolation passed", flush=True)
        actors = (
            c.post(
                "/api/eval/actors",
                json={
                    "customers": 1,
                    "riders": 0,
                    "restaurants": 1,
                    "near": {"lat": 28.6, "lng": 77.2},
                    "rider_capacity": 2,
                },
            )
            .raise_for_status()
            .json()
        )
        customer = actors["customers"][0]
        auth = {"Authorization": "Bearer " + customer["token"]}
        headers = dict(auth, **{"Idempotency-Key": uuid.uuid4().hex})
        payload = body(actors["restaurants"][0])
        o = (
            c.post("/api/orders", json=payload, headers=headers)
            .raise_for_status()
            .json()
        )
        oid = o["id"]
        assert c.post("/api/orders", json=payload, headers=headers).json()["id"] == oid
        assert c.get("/api/orders/" + oid).status_code == 401
        payment = signed(o)
        assert c.post("/api/payments/webhook", **payment).status_code == 200
        assert c.post("/api/payments/webhook", **payment).status_code == 409
        for question in ["Where is my order?", "Why is it late?"]:
            result = (
                c.post(
                    "/api/support/ask",
                    json={"order_id": oid, "question": question},
                    headers=auth,
                )
                .raise_for_status()
                .json()
            )
            print(
                result["mode"],
                result["model"],
                result["tools"][0],
                result["answer"],
                flush=True,
            )
            assert result["mode"] == expected, (
                "AI provider unavailable or returned invalid tool"
            )
            assert result["order"]["paid"] and result["order"]["status"] == "PLACED"
            assert "PLACED" in result["answer"] and result["delay_reason"] == "unknown"
        assert (
            c.post(
                f"/api/orders/{oid}/status", headers=auth, json={"status": "CANCELLED"}
            ).status_code
            == 200
        )
        print("Auth, idempotency, payment, replay, model and cancellation passed")


if __name__ == "__main__":
    check()
