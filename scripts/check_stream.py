"""Live HTTP smoke test. Use a fresh isolated evaluation database."""

import asyncio
import json
import os

import httpx

from scripts.simulate import body, signed


async def main():
    base = os.getenv("BASE_URL", "http://127.0.0.1:8000")
    async with httpx.AsyncClient(base_url=base + "/api/", timeout=75) as client:

        async def request(path, actor=None, method="POST", **kwargs):
            if actor:
                kwargs.setdefault("headers", {})["Authorization"] = (
                    "Bearer " + actor["token"]
                )
            response = await client.request(method, path, **kwargs)
            return response.raise_for_status().json()

        near = {"lat": 12.9716, "lng": 77.5946}
        timeout_test = os.getenv("CHECK_TIMEOUT") == "1"
        data = await request(
            "eval/actors",
            json={
                "riders": 2 if timeout_test else 1,
                "customers": 1,
                "restaurants": 1,
                "near": near,
                "rider_capacity": 2,
            },
        )
        customer, shop, rider = [
            data[k][0] for k in ("customers", "restaurants", "riders")
        ]
        o = await request(
            "orders", customer, json=body(shop), headers={"Idempotency-Key": "live"}
        )
        path = "orders/" + o["id"]
        route = "riders/" + rider["id"]

        async def status(actor, state):
            await request(path + "/status", actor, json={"status": state})

        async with client.stream(
            "GET",
            path + "/track",
            headers={"Authorization": "Bearer " + customer["token"]},
        ) as response:
            response.raise_for_status()
            assert response.headers["content-type"].startswith("text/event-stream")
            lines = response.aiter_lines()

            async def event():
                async for line in lines:
                    if line.startswith("data:"):
                        return json.loads(line[5:])
                raise AssertionError("Stream ended early")

            assert (await event())["status"] == "PLACED"
            await request("payments/webhook", **signed(o))
            await status(shop, "ACCEPTED")
            await status(shop, "READY")
            for _ in range(50):
                pending = (await request(route + "/offers", rider, "GET"))["offers"]
                if pending:
                    break
                await asyncio.sleep(0.1)
            assert pending, "Check worker availability and previous test riders"
            if timeout_test:
                started = asyncio.get_running_loop().time()
                support = await request(
                    "support/ask",
                    customer,
                    json={"order_id": o["id"], "question": "Why is it late?"},
                )
                if os.getenv("EXPECT_AI_MODE"):
                    assert support["mode"] == os.environ["EXPECT_AI_MODE"]
                    assert support["tools"][0] == "classify_delay"
                assert support["delay_reason"] == "awaiting_rider"
                print(support["answer"], flush=True)
                await asyncio.sleep(
                    max(0, 31 - (asyncio.get_running_loop().time() - started))
                )
                try:
                    await request(
                        route + "/offers/" + pending[0]["offer_id"] + "/accept", rider
                    )
                except httpx.HTTPStatusError as err:
                    assert err.response.status_code == 409
                else:
                    raise AssertionError("Expired offer accepted")
                rider = data["riders"][1]
                route = "riders/" + rider["id"]
                pending = (await request(route + "/offers", rider, "GET"))["offers"]
                assert pending and pending[0]["order_id"] == o["id"]
                print("Expired offer rejected with 409 and reassigned to second rider")
            await request(
                route + "/offers/" + pending[0]["offer_id"] + "/accept", rider
            )
            await status(rider, "PICKED_UP")
            while (before := await event())["status"] != "PICKED_UP":
                pass
            await request(route + "/location", rider, json={"lat": 12.98, "lng": 77.6})
            after = await event()
            while after["status"] == "PICKED_UP" and after["location"]["lat"] != 12.98:
                after = await event()
            assert (
                after["location"]["lat"] == 12.98
                and after["eta_minutes"] < before["eta_minutes"]
            )
            if os.getenv("EXPECT_AI_MODE") == "qwen":
                progress = await request(
                    "support/ask",
                    customer,
                    json={"order_id": o["id"], "question": "Where is my order?"},
                )
                assert (
                    progress["mode"] == "qwen"
                    and progress["tools"][0] == "get_tracking"
                )
                assert progress["order"]["status"] == "PICKED_UP"
                assert progress["order"]["eta_minutes"] == after["eta_minutes"]
                print(progress["model"], progress["answer"], flush=True)
            await status(rider, "DELIVERED")
            # A periodic refresh can arrive during the support request.
            final = await event()
            while final["status"] == "PICKED_UP":
                final = await event()
            if os.getenv("EXPECT_AI_MODE") == "qwen":
                completed = await request(
                    "support/ask",
                    customer,
                    json={"order_id": o["id"], "question": "Where is my order?"},
                )
                assert (
                    completed["mode"] == "qwen"
                    and completed["order"]["location"] is None
                )
                assert "DELIVERED" in completed["answer"]
                print(completed["model"], completed["answer"], flush=True)
            assert final["status"] == "DELIVERED" and final["location"] is None
            print(
                "SSE passed",
                before["eta_minutes"],
                "->",
                after["eta_minutes"],
                "minutes, delivered",
            )


if __name__ == "__main__":
    asyncio.run(asyncio.wait_for(main(), 95))
