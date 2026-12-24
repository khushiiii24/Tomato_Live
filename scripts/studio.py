"""Private, disposable loopback demo. Production imports app.main directly."""

import os
from threading import Lock

from fastapi import Request
from fastapi.responses import JSONResponse

from app.domain import require
from app.main import Fixture, User, actors, app, dispatch_view, read, verify
from scripts.simulate import signed

fixture_lock = Lock()
fixture = None


@app.post("/studio/start", include_in_schema=False)
def start(request: Request):
    global fixture
    with fixture_lock:
        if fixture is None:
            fixture = actors(
                Fixture(
                    riders=5,
                    restaurants=1,
                    customers=1,
                    near={"lat": 12.971848, "lng": 77.594697},
                    rider_capacity=2,
                ),
                request,
            )
        return JSONResponse(fixture, headers={"Cache-Control": "no-store"})


@app.middleware("http")
async def local_only(request: Request, call_next):
    base = os.environ["BASE_URL"]
    if (
        request.client.host != "127.0.0.1"
        or "http://" + request.headers.get("host", "") != base
        or request.headers.get("origin", base) != base
        or request.headers.get("sec-fetch-site") == "cross-site"
    ):
        return JSONResponse({"detail": "Local demo only"}, 403)
    return await call_next(request)


@app.get("/studio/feed", include_in_schema=False)
def feed(oid: str | None = None):
    return dispatch_view(oid)


@app.post("/studio/pay/{oid}", include_in_schema=False)
def pay(oid: str, user: User):
    require(user["role"] == "customer", "FORBIDDEN", 403)
    payment = signed(read(oid, user))
    return verify(payment["content"], payment["headers"]["X-Signature"])
