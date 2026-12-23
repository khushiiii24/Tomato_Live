import asyncio
import hashlib
import hmac
import json
import os
import random
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Literal

import jwt
from fastapi import Depends, FastAPI, Header, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import (
    FileResponse,
    JSONResponse,
    RedirectResponse,
    StreamingResponse,
)
from fastapi.security import HTTPBearer
from pydantic import BaseModel, Field, ValidationError
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException

from . import db
from .db import one, transaction, uid
from .domain import accept, distance, emit, enqueue, order, release, require, snapshot
from .support import answer, classify_delay, provider


@asynccontextmanager
async def lifespan(app):
    provider()
    if len(os.environ["JWT_SECRET"]) < 32 or not os.environ["WEBHOOK_SECRET"]:
        raise RuntimeError("Set JWT_SECRET (32+ characters) and WEBHOOK_SECRET")
    db.init()
    yield
    db.pool.closeall()


app = FastAPI(title="Tomato Live", version="1.0", lifespan=lifespan)


@app.exception_handler(HTTPException)
@app.exception_handler(RequestValidationError)
@app.exception_handler(Exception)
async def error(request, exc):
    status, code = 500, "INTERNAL_ERROR"
    if isinstance(exc, HTTPException):
        status, code = exc.status_code, str(exc.detail)
    elif isinstance(exc, RequestValidationError):
        status, code = 422, "INVALID_INPUT"
    return JSONResponse(
        {
            "error": {
                "code": code,
                "message": code.replace("_", " ").capitalize(),
                "request_id": uid(),
            }
        },
        status,
    )


class Point(BaseModel):
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)


class Fixture(BaseModel):
    riders: int = Field(ge=0, le=500)
    restaurants: int = Field(ge=0, le=500)
    customers: int = Field(ge=0, le=1000)
    near: Point
    rider_capacity: int = Field(default=2, ge=1, le=10)


class Item(BaseModel):
    item_id: Literal["meal-1", "drink-1"]
    quantity: int = Field(gt=0, le=100)


class Create(BaseModel):
    restaurant_id: str
    items: list[Item] = Field(min_length=1, max_length=100)
    dropoff: Point


class Change(BaseModel):
    status: Literal["ACCEPTED", "READY", "PICKED_UP", "DELIVERED", "CANCELLED"]


class Amount(BaseModel):
    order_id: str
    amount: int = Field(gt=0, strict=True)


class Payment(BaseModel):
    id: str = Field(min_length=1, max_length=150)
    type: Literal["payment.succeeded"]
    data: Amount


class Question(BaseModel):
    order_id: str
    question: str = Field(min_length=1, max_length=500)


def token(actor, role):
    return jwt.encode(
        {"sub": actor, "role": role, "exp": int(time.time()) + 86400},
        os.environ["JWT_SECRET"],
        algorithm="HS256",
    )


def limit(actor, maximum):
    with transaction() as c:
        row = one(
            c,
            """INSERT INTO limits VALUES(%s,floor(extract(epoch FROM clock_timestamp())/60),1)
            ON CONFLICT(actor) DO UPDATE SET bucket=excluded.bucket,
            hits=CASE WHEN limits.bucket=excluded.bucket THEN limits.hits+1 ELSE 1 END RETURNING hits""",
            actor,
        )
    require(row["hits"] <= maximum, "RATE_LIMITED", 429)


bearer = HTTPBearer(auto_error=False)


def auth(credentials: Annotated[object, Depends(bearer)]):
    require(credentials, "TOKEN_REQUIRED", 401)
    try:
        user = jwt.decode(
            credentials.credentials,
            os.environ["JWT_SECRET"],
            algorithms=["HS256"],
            options={"require": ["sub", "role", "exp"]},
        )
    except jwt.InvalidTokenError:
        raise HTTPException(401, "INVALID_TOKEN")
    limit(user["sub"], int(os.getenv("RPM", "1800")))
    return user


User = Annotated[dict, Depends(auth)]


def owns(user, role, actor):
    require(user["role"] == role and user["sub"] == actor, "FORBIDDEN", 403)


@app.get("/")
@app.get("/health")
def health(request: Request):
    if request.url.path == "/" and "text/html" in request.headers.get("accept", ""):
        return RedirectResponse("/dashboard")
    with transaction() as c:
        return {
            "service": "Tomato Live",
            "docs": "/docs",
            "queue": one(c, "SELECT count(*) n FROM jobs")["n"],
        }


@app.get("/dashboard", include_in_schema=False)
def dashboard():
    return FileResponse(Path(__file__).with_name("dashboard.html"))


@app.get("/dashboard/{asset}", include_in_schema=False)
def dashboard_asset(asset: str):
    require(
        asset
        in {
            "studio.js",
            "studio.css",
            "map.js",
            "leaflet.js",
            "leaflet.css",
            "leaflet-LICENSE.txt",
            "tracks.json",
        },
        "NOT_FOUND",
        404,
    )
    return FileResponse(Path(__file__).with_name(asset))


def dispatch_view(oid=None, customer=None):
    with transaction() as c:
        c.execute(
            """SELECT l.rider id,l.lat,l.lng,a.capacity,a.active,a.reserved
                     FROM locations l JOIN actors a ON a.id=l.rider
                     WHERE l.seen>clock_timestamp()-interval '60 seconds' AND (%s::text IS NULL OR l.rider IN (SELECT actor FROM demo_members WHERE owner_id=%s))
                     ORDER BY l.rider LIMIT 500""",
            (customer, customer),
        )
        riders = c.fetchall()
        c.execute(
            """SELECT id,status,total,paid,rider,created FROM orders
                     WHERE (%s::text IS NULL OR customer=%s)
                     ORDER BY created DESC LIMIT 100""",
            (customer, customer),
        )
        orders = c.fetchall()
        view = {"riders": riders, "orders": orders, "events": [], "order": None}
        if not oid and orders:
            oid = orders[0]["id"]
        if oid:
            o = order(c, oid)
            require(customer is None or o["customer"] == customer, "FORBIDDEN", 403)
            shop = one(c, "SELECT lat,lng FROM actors WHERE id=%s", o["restaurant"])
            view["order"] = dict(
                snapshot(c, o), pickup=shop, dropoff={"lat": o["lat"], "lng": o["lng"]}
            )
            view["offer"] = one(
                c,
                """SELECT id,rider,expires FROM offers WHERE oid=%s
                                  AND state='pending' AND expires>clock_timestamp()""",
                oid,
            )
            c.execute(
                """SELECT data->>'status' status,(data->>'paid')::boolean paid,
                         data->>'rider' rider,min(at) at FROM events WHERE oid=%s
                         GROUP BY 1,2,3 ORDER BY min(id)""",
                (oid,),
            )
            view["events"] = c.fetchall()
        return view


@app.get("/api/admin/dispatch")
def dispatch_feed(user: User, oid: str | None = None):
    require(user["role"] == "admin", "FORBIDDEN", 403)
    return dispatch_view(oid)


@app.get("/api/admin/operations")
def operations(user: User):
    require(user["role"] == "admin", "FORBIDDEN", 403)
    with transaction() as c:
        c.execute("SELECT status,count(*) n FROM orders GROUP BY status")
        counts = {r["status"]: r["n"] for r in c.fetchall()}
        stats = one(
            c,
            """SELECT count(*) online,coalesce(sum(active),0) busy,
                       coalesce(sum(capacity-active-reserved),0) available
                       FROM actors a JOIN locations l ON a.id=l.rider
                       WHERE seen>clock_timestamp()-interval '60 seconds'""",
        )
        c.execute("""SELECT * FROM orders WHERE status NOT IN ('CANCELLED','DELIVERED')
                     ORDER BY created LIMIT 50""")
        recent = []
        for o in c.fetchall():
            data = snapshot(c, o)
            recent.append(dict(data, reason=classify_delay(data)))
        return {"counts": counts, "stats": stats, "orders": recent}


@app.post("/api/eval/actors")
def actors(body: Fixture, request: Request):
    require(os.getenv("ENABLE_EVAL") == "1", "DISABLED", 404)
    limit("eval:" + request.client.host, 30)
    return make_actors(body)


def make_actors(body, demo=False):
    result = {}
    with transaction() as c:
        for role in ("rider", "restaurant", "customer"):
            rows = result[role + "s"] = []
            for i in range(getattr(body, role + "s")):
                actor = uid()
                cap = body.rider_capacity if role == "rider" else 0
                lat = (
                    max(-90, min(90, body.near.lat + random.uniform(-0.002, 0.002)))
                    if i
                    else body.near.lat
                )
                lng = body.near.lng
                c.execute(
                    "INSERT INTO actors(id,role,lat,lng,capacity) VALUES(%s,%s,%s,%s,%s)",
                    (actor, role, lat, lng, cap),
                )
                rows.append({"id": actor, "token": token(actor, role)})
                if cap:
                    rows[-1]["capacity"] = cap
                    c.execute(
                        "INSERT INTO locations(rider,lat,lng) VALUES(%s,%s,%s)",
                        (actor, lat, lng),
                    )
        if demo:
            customer = result["customers"][0]["id"]
            for group in result.values():
                for member in group:
                    c.execute(
                        "INSERT INTO demo_members VALUES (%s,%s)",
                        (member["id"], customer),
                    )
    return result


@app.post("/api/orders", status_code=201)
def create(
    body: Create,
    user: User,
    key: Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=150)],
):
    require(user["role"] == "customer", "FORBIDDEN", 403)
    prices = {"meal-1": 25000, "drink-1": 5000}
    total = sum(prices[i.item_id] * i.quantity for i in body.items)
    with transaction() as c:
        require(
            one(
                c,
                "SELECT 1 FROM actors WHERE id=%s AND role='restaurant' AND (SELECT owner_id FROM demo_members WHERE actor=id) IS NOT DISTINCT FROM (SELECT owner_id FROM demo_members WHERE actor=%s)",
                body.restaurant_id,
                user["sub"],
            ),
            "INVALID_RESTAURANT",
            422,
        )
        o = one(
            c,
            """INSERT INTO orders(id,customer,restaurant,lat,lng,total,idem,body)
            VALUES(%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT(customer,idem) DO NOTHING RETURNING *""",
            uid(),
            user["sub"],
            body.restaurant_id,
            body.dropoff.lat,
            body.dropoff.lng,
            total,
            key,
            body.model_dump_json(),
        )
        if o:
            return emit(c, o["id"])
        old = one(
            c, "SELECT * FROM orders WHERE customer=%s AND idem=%s", user["sub"], key
        )
        require(old["body"] == body.model_dump(), "KEY_CONFLICT")
        return one(
            c, "SELECT data FROM events WHERE oid=%s ORDER BY id LIMIT 1", old["id"]
        )["data"]


@app.get("/api/orders/{id}")
def read(id: str, user: User):
    with transaction() as c:
        o = order(c, id)
        require(
            user["role"] == "admin"
            or user["sub"] in (o["customer"], o["restaurant"], o["rider"]),
            "FORBIDDEN",
            403,
        )
        return snapshot(c, o)


@app.post("/api/orders/{id}/status")
def change(id: str, body: Change, user: User):
    new = body.status
    with transaction() as c:
        o = order(c, id, True)
        old = o["status"]
        if new == "CANCELLED":
            require(old in ("PLACED", "ACCEPTED", "READY"), "CANNOT_CANCEL")
            require(
                user["role"] == "admin"
                or user["sub"] == o["restaurant"]
                or (user["sub"] == o["customer"] and old == "PLACED"),
                "FORBIDDEN",
                403,
            )
            f = one(
                c,
                "SELECT * FROM offers WHERE oid=%s AND state='pending' FOR UPDATE",
                id,
            )
            if f:
                release(c, f, "cancelled")
        else:
            role = "restaurant" if new in ("ACCEPTED", "READY") else "rider"
            owns(user, role, o[role])
            require(
                {
                    "PLACED": "ACCEPTED",
                    "ACCEPTED": "READY",
                    "READY": "PICKED_UP",
                    "PICKED_UP": "DELIVERED",
                }.get(old)
                == new,
                "ILLEGAL_TRANSITION",
            )
            require(o["paid"], "PAYMENT_REQUIRED")
        if new == "READY":
            enqueue(c, id)
        if new in ("DELIVERED", "CANCELLED") and o["rider"]:
            c.execute("UPDATE actors SET active=active-1 WHERE id=%s", (o["rider"],))
        c.execute(
            "UPDATE orders SET status=%s,ready=CASE WHEN %s='READY' THEN now() ELSE ready END WHERE id=%s",
            (new, new, id),
        )
        result = emit(c, id)
        if new == "READY" and os.getenv("VERCEL_DISPATCH") == "1":
            # Publish before commit. A subscriber locks this row until commit or rollback.
            from anyio import from_thread

            from .subscriber import wake

            from_thread.run(wake, id, 0)
        return result


def verify(raw, signature):
    try:
        parts = dict(p.strip().split("=", 1) for p in signature.split(","))
        ts = parts["t"]
        digest = hmac.new(
            os.environ["WEBHOOK_SECRET"].encode(),
            ts.encode() + b"." + raw,
            hashlib.sha256,
        ).hexdigest()
        require(
            abs(time.time() - int(ts)) <= 300
            and hmac.compare_digest(digest, parts["v1"]),
            "INVALID_SIGNATURE",
            401,
        )
    except (ValueError, KeyError, TypeError, OverflowError):
        raise HTTPException(401, "INVALID_SIGNATURE")
    try:
        event = Payment.model_validate_json(raw)
    except ValidationError:
        raise HTTPException(422, "INVALID_PAYMENT")
    with transaction() as c:
        o = order(c, event.data.order_id, True)
        require(o["total"] == event.data.amount, "AMOUNT_MISMATCH")
        require(o["status"] == "PLACED" and not o["paid"], "PAYMENT_CLOSED")
        require(
            one(
                c,
                "INSERT INTO payments VALUES(%s,%s) ON CONFLICT DO NOTHING RETURNING id",
                event.id,
                o["id"],
            ),
            "REPLAY",
        )
        c.execute("UPDATE orders SET paid=true WHERE id=%s", (o["id"],))
        return emit(c, o["id"])


@app.post(
    "/api/payments/webhook",
    openapi_extra={
        "requestBody": {
            "content": {
                "application/json": {
                    "example": {
                        "id": "evt1",
                        "type": "payment.succeeded",
                        "data": {"order_id": "example", "amount": 25000},
                    }
                }
            }
        }
    },
)
async def webhook(request: Request, x_signature: str = Header()):
    return await run_in_threadpool(verify, await request.body(), x_signature)


@app.post("/api/riders/{id}/location")
def locate(id: str, body: Point, user: User):
    owns(user, "rider", id)
    with transaction() as c:
        c.execute(
            """INSERT INTO locations(rider,lat,lng) VALUES(%s,%s,%s) ON CONFLICT(rider)
            DO UPDATE SET lat=excluded.lat,lng=excluded.lng,seen=clock_timestamp()""",
            (id, body.lat, body.lng),
        )
        c.execute(
            "SELECT id FROM orders WHERE rider=%s AND status IN ('READY','PICKED_UP') ORDER BY id FOR UPDATE",
            (id,),
        )
        for row in c.fetchall():
            emit(c, row["id"])
    return {"online": True}


@app.get("/api/riders/{id}/offers")
def offers(id: str, user: User):
    owns(user, "rider", id)
    with transaction() as c:
        c.execute(
            "SELECT id offer_id,oid order_id FROM offers WHERE rider=%s AND state='pending' AND expires>clock_timestamp()",
            (id,),
        )
        return {"offers": c.fetchall()}


@app.post("/api/riders/{id}/offers/{offerId}/accept")
def claim(id: str, offerId: str, user: User):
    owns(user, "rider", id)
    with transaction() as c:
        result = accept(c, id, offerId)
    require(result, "OFFER_EXPIRED")
    return result


@app.get("/api/riders/{id}/route")
def route(id: str, user: User):
    owns(user, "rider", id)
    with transaction() as c:
        start = one(c, "SELECT * FROM locations WHERE rider=%s", id)
        c.execute(
            """SELECT o.id,o.lat,o.lng,o.status,o.restaurant,a.lat shop_lat,a.lng shop_lng
            FROM orders o JOIN actors a ON a.id=o.restaurant
            WHERE o.rider=%s AND o.status IN ('READY','PICKED_UP')""",
            (id,),
        )
        rows = c.fetchall()
        stops = []
        while rows:

            def target(row):
                if row["status"] == "READY":
                    return {"lat": row["shop_lat"], "lng": row["shop_lng"]}
                return {"lat": row["lat"], "lng": row["lng"]}

            row = min(rows, key=lambda r: distance(start, target(r)))
            start = target(row)
            if row["status"] == "READY":
                group = [
                    r
                    for r in rows
                    if r["restaurant"] == row["restaurant"] and r["status"] == "READY"
                ]
                for r in group:
                    r["status"] = "PICKED_UP"
                stops.append(
                    dict(start, action="pickup", orders=[r["id"] for r in group])
                )
            else:
                stops.append(dict(start, action="dropoff", orders=[row["id"]]))
                rows.remove(row)
        return {"stops": stops}


@app.post("/api/support/ask")
def ask(body: Question, user: User):
    with transaction() as c:
        o = order(c, body.order_id)
        owns(user, "customer", o["customer"])
        data = snapshot(c, o)
    limit("support:" + user["sub"], 30)
    return answer(body.question, data, lambda: read(body.order_id, user))


def history(oid, last):
    with transaction() as c:
        c.execute(
            "SELECT id,data FROM events WHERE oid=%s AND id>%s ORDER BY id LIMIT 100",
            (oid, last),
        )
        return c.fetchall()


@app.get("/api/orders/{id}/track", response_class=StreamingResponse)
def track(
    id: str, user: User, last_event_id: Annotated[int | None, Header(ge=0)] = None
):
    with transaction() as c:
        o = order(c, id, True)
        owns(user, "customer", o["customer"])
        latest = one(c, "SELECT max(id) n FROM events WHERE oid=%s", id)["n"]
        initial = snapshot(c, o)

    async def stream():
        last = last_event_id
        data = initial
        if last is None or last >= latest:
            last = latest
            yield f"id: {last}\nevent: snapshot\ndata: {json.dumps(data)}\n\n"
            if data["status"] in ("DELIVERED", "CANCELLED"):
                return
        idle = 0
        while time.time() < user["exp"]:
            rows = await run_in_threadpool(history, id, last)
            for row in rows:
                last, data = row["id"], row["data"]
                yield f"id: {last}\nevent: update\ndata: {json.dumps(data)}\n\n"
                if data["status"] in ("DELIVERED", "CANCELLED"):
                    return
            if not rows:
                idle += 1
                if idle % 20 == 0:
                    data = await run_in_threadpool(read, id, user)
                    yield f"event: refresh\ndata: {json.dumps(data)}\n\n"
                await asyncio.sleep(0.5)

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


if os.getenv("PUBLIC_DEMO") == "1" and os.getenv("ENABLE_EVAL") == "1":

    @app.post("/demo/start", include_in_schema=False)
    def demo_start(request: Request):
        limit("demo:" + request.client.host, 10)
        return JSONResponse(
            make_actors(
                Fixture(
                    riders=5,
                    restaurants=1,
                    customers=1,
                    near={"lat": 12.971848, "lng": 77.594697},
                    rider_capacity=2,
                ),
                demo=True,
            ),
            headers={"Cache-Control": "no-store"},
        )

    def demo_customer(user):
        require(user["role"] == "customer", "FORBIDDEN", 403)
        with transaction() as c:
            require(
                one(c, "SELECT 1 FROM demo_members WHERE owner_id=%s", user["sub"]),
                "FORBIDDEN",
                403,
            )
        return user["sub"]

    @app.get("/demo/feed", include_in_schema=False)
    def demo_feed(user: User, oid: str | None = None):
        return dispatch_view(oid, demo_customer(user))

    @app.post("/demo/pay/{oid}", include_in_schema=False)
    def demo_pay(oid: str, user: User):
        from scripts.simulate import signed

        demo_customer(user)
        payment = signed(read(oid, user))
        return verify(payment["content"], payment["headers"]["X-Signature"])
