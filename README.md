<h1 align="center"><img src="docs/tomato-live.svg" alt="Tomato Live — Order dispatch and live tracking" width="100%"></h1>

<p align="center">
  <a href="https://tomato-live-murex.vercel.app/dashboard"><strong>Run the live demo</strong></a> ·
  <a href="https://tomato-live-murex.vercel.app/docs">Swagger API</a> ·
  <a href="https://tomato-live-murex.vercel.app/health">Service health</a> ·
  <a href="ARCHITECTURE.md">Architecture</a> ·
  <a href="TESTING.md">Benchmarks</a> ·
  <a href="AI_USAGE.md">AI usage log</a>
</p>

<p align="center">
  <a href="https://github.com/khushiiii24/Tomato_Live/actions/workflows/tests.yml"><img alt="Integration tests" src="https://github.com/khushiiii24/Tomato_Live/actions/workflows/tests.yml/badge.svg?branch=master"></a>
  <img alt="Python 3.13" src="https://img.shields.io/badge/Python-3.13-345879">
  <img alt="FastAPI" src="https://img.shields.io/badge/API-FastAPI-087a60">
  <img alt="PostgreSQL with PostGIS" src="https://img.shields.io/badge/PostgreSQL-PostGIS-345879">
  <img alt="Qwen 2.5" src="https://img.shields.io/badge/AI-Qwen_2.5-bc3824">
</p>

**Tomato Live** matches a paid, ready order with the nearest eligible rider. Customers can follow the delivery on a map and ask about its progress. The backend checks rider capacity even when several workers compete for the same rider.

| Delivered | Simulated riders | Ready to acceptance · p95 | Duplicate assignments | Capacity violations |
|:---:|:---:|:---:|:---:|:---:|
| **300 / 300** | **100** | **4.24 s** | **0** | **0** |

In the hosted test on 26 December 2026 after the database recovery fix, order creation took **119.61 s**. The final delivery finished at **134.84 s**. These are simulated results from one run. [Compare earlier runs and audit queries](TESTING.md).

[Demo](#try-the-demo) · [Workflow](#order-workflow) · [Architecture](#system-architecture) · [Requirements](#challenge-requirements) · [Setup](#run-locally) · [API](#api-reference) · [Tests](#verification) · [Deployment](#deployment)

## Try the demo

1. Open the [public dashboard](https://tomato-live-murex.vercel.app/dashboard) and click **Run demo**. Each new session includes a customer, a restaurant and five simulated riders. Keep the tab visible.
2. Watch the timeline advance through payment, restaurant acceptance and food preparation. Once a rider accepts, follow the route from Tomato Kitchen to the drop-off.
3. Ask **Where is my order?** during transit. Compare the distance and ETA with the map. Try **Why is it late?** and check that the answer reflects a recorded reason.
4. After delivery, ask again. To control each step, choose **New order**, select a destination and follow the orange action button.

> [!TIP]
> No login is needed for the public demo. Reloading creates a fresh session. The [operator dashboard](https://tomato-live-murex.vercel.app/dashboard?admin) requires an admin JWT.

## Order workflow

```mermaid
flowchart TD
    P([PLACED]) --> V{Payment verified?}
    V -->|No| W[Wait for a valid signed event]
    W --> V
    V -->|Restaurant accepts| A[ACCEPTED]
    A -->|Food prepared| R[READY]
    R --> J[Queue dispatch job]
    J --> F{Eligible rider nearby?}
    F -->|No| B[Retry with backoff]
    B --> F
    F -->|Yes| O[Reserve one slot and offer]
    O --> T{Accepted within 30 s?}
    T -->|Expired| X[Release slot and try next rider]
    X --> F
    T -->|Valid acceptance| L[Assign rider atomically]
    L -->|Rider collects food| U[PICKED_UP]
    U -->|Delivery confirmed| D([DELIVERED])
    classDef start fill:#fff0ec,stroke:#df4128,color:#802415
    classDef finish fill:#d8f7ec,stroke:#087a60,color:#064e3b
    classDef queue fill:#eaf1ff,stroke:#426596,color:#19385c
    class P,A,R start
    class J,O,L queue
    class U,D finish
```

**Payment and assignment are separate from order status.** Payment sets `paid` while the order stays `PLACED`. A rider can accept while it stays `READY`. Only pickup advances it to `PICKED_UP`.

**Cancellation** is available to the customer while `PLACED` and to the restaurant or admin through `READY`. Cancelling releases a pending reservation or active slot. After pickup, cancellation returns HTTP 409.

## System architecture

```mermaid
flowchart LR
    C[Customer] -->|Order and questions| A[FastAPI]
    R[Restaurant] -->|Status| A
    P[Mock payments] -->|Signed webhook| A
    M[Rider] -->|GPS and acceptance| A
    A <-->|Orders and events| DB[(PostgreSQL + PostGIS)]
    A -->|Wake on READY| Q[Vercel Queues]
    Q --> S[Dispatch subscriber]
    S <-->|Jobs and offers| DB
    A <-->|Select topic| AI[Qwen intent routing]
    A -->|SSE updates| C
```

| Design question | Implementation |
| --- | --- |
| Can two riders receive the same assignment? | A partial unique index allows one pending or accepted offer per order. Acceptance locks the order and offer before updating the rider. |
| Can two workers overfill one rider? | The worker locks the rider and rechecks `active + reserved < capacity` before reserving a slot. |
| How are stale riders excluded? | Location pings arrive every 5 seconds. Dispatch filters out riders silent for 60 seconds and rechecks freshness before acceptance. |
| What if a connection drops? | The pool checks idle connections before application queries. Tracking clients can resume using `Last-Event-ID`. |
| How is the ETA displayed? | The demo uses cached OSRM road routes and simulated GPS in Bengaluru. The dashboard polls every 1.8 seconds. API clients can subscribe directly over SSE. |

Docker runs a continuous worker against the same SQL job table. See [data model, transaction boundaries and recovery](ARCHITECTURE.md) for implementation details.

### AI customer support

`POST /api/support/ask` checks order ownership before reading data. Qwen selects a topic. The server validates the choice, refreshes the order and builds the response from read-only results.

| Customer question | Tool | Evidence |
| --- | --- | --- |
| Did my payment go through? | `get_order` | Payment flag and order status |
| Where is my order? | `get_tracking` | Rider position, distance and ETA when available |
| Why is it late? | `classify_delay` | Recorded order conditions or no verified reason |

<details>
<summary><strong>Model, fallback and routing diagnostics</strong></summary>

The public API runs the [Qwen2.5-0.5B-Instruct Q4_0 model](https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct-GGUF) on the function CPU. No inference API key is needed. The first request on a new instance downloads about 429 MB from the pinned revision and verifies the SHA-256 digest. Allow extra time for cold starts. Free hosting quotas still apply.

Try **Where is my order?** and **Why is it late?** on a selected order. The returned mode is `qwen` after successful inference or `classifier` on fallback. The API exposes the model's proposed tool in `model_tool`, the first executed tool in `tools[0]` and any correction in `routing_adjusted`. The model selects a topic. Only server code reads order data and writes the final answer.

Run `python -m scripts.check_llm` with BASE_URL set to the public site to check model identity, ownership and grounded tool choices. This creates synthetic demo sessions. Vercel installs llama-cpp-python via pyproject.toml. For standalone Qwen mode install those dependencies with uv on a compatible CPU and set AI_PROVIDER=qwen. The default requirements.txt and Docker profile keep the separate Ollama, OpenAI and local options.

</details>

## Challenge requirements

The links below map each implemented requirement to its source and verification steps.

| Requirement | Implementation | How to verify |
| --- | --- | --- |
| M1 · Roles and validation | [JWT and ownership checks](app/main.py) | [API tests](tests/test_api.py) cover permissions and invalid input. |
| M2 · Order lifecycle | [State rules](app/domain.py) and [order API](app/main.py) | Repeat an order with the same `Idempotency-Key` and confirm the ID stays the same. |
| M3 · Rider locations | [PostGIS schema](app/schema.sql) and [location filtering](app/worker.py) | The offline test excludes riders silent for 60 seconds. |
| M4 · Dispatch | [Queue subscriber](app/subscriber.py) and [worker](app/worker.py) | [Parallel tests](tests/test_api.py) check capacity. The [stream probe](scripts/check_stream.py) checks reassignment after 30 seconds. |
| M5 · Live tracking | [Server-sent events](app/main.py) | Follow the ETA and delivery event in the [tracking probe](scripts/check_stream.py). |
| M6 · Payments | [Signed webhook](app/main.py) | [Payment tests](tests/test_api.py) cover stale signatures and conflicting replays. |
| M7 · AI support | [Qwen](app/qwen.py) and [order tools](app/support.py) | [Support checks](scripts/check_llm.py) compare responses with order facts. |
| G1 and G2 · Concurrency and simulation | [Race tests](tests/test_api.py) and [moving riders](scripts/simulate.py) | See the [simulator profiles and audit queries](TESTING.md). |
| Bonus · Batching, surge and rate limits | [Dispatch](app/worker.py) and [request limits](app/main.py) | [Route and surge checks](scripts/check_bonus.py) and [HTTP 429 results](TESTING.md). |

## Run locally

### Docker Compose with PostGIS

From the repository root, copy [`.env.example`](.env.example) to `.env`. Set independent random values for `POSTGRES_PASSWORD`, `JWT_SECRET` and `WEBHOOK_SECRET`. For local test actors, set `ENABLE_EVAL=1`. Keep `.env` private.

```sh
# Run once for each secret
python -c "import secrets; print(secrets.token_hex(32))"

docker compose up --build -d
docker compose ps
docker compose exec api python -m scripts.issue admin
```

Open the [local dashboard](http://localhost:8000/dashboard), paste the generated admin token and click **Connect**. Open [Swagger](http://localhost:8000/docs) to test individual endpoints.

```sh
docker compose exec api python -m scripts.simulate --orders 10 --riders 5 --seconds 10
docker compose logs worker
```

Stop with `docker compose down`. The named volume retains data.

<details>
<summary><strong>Windows · Interactive studio, manual API and local simulation</strong></summary>

Install Python 3.13 and PostgreSQL 14 or newer. Add the PostgreSQL tools to `PATH` or set `PG_BIN`. Run as a regular user.

```powershell
python -m pip install -r requirements.txt
python -m scripts.demo studio
```

Open the printed dashboard URL (normally http://127.0.0.1:8010/dashboard). This isolated mode uses the installed PostgreSQL tools and a temporary database. It needs no Docker, API keys, Swagger or token entry. Use only synthetic data. Keep the terminal and dashboard open. Ctrl+C discards the session.

1. The studio starts with five simulated riders and one unpaid order. Choose **Run demo** to play one delivery. Pause to take over at any stage.
2. For manual testing choose **New order**, select a meal, quantity and destination, and place it. Use the orange button to confirm the mock payment, accept at the restaurant, and mark food ready. The actual queue worker selects a rider. Accept within 30 seconds or watch the next offer appear.
3. Confirm pickup, use **Move rider closer** to send GPS changes, then mark delivered. Each milestone uses a stored event timestamp. Ask support for a status or delay explanation. Select an order in the list to see its history. Cancel before pickup to release capacity.
4. Zoom and drag the Leaflet map or use the recenter button. Street tiles come from [OpenStreetMap contributors](https://www.openstreetmap.org/copyright) and require internet access. Three central Bengaluru destinations use cached outbound and return driving routes from [OSRM](https://project-osrm.org/). The demo accelerates simulated rider movement along these roads. GPS heartbeats run every five seconds with the dashboard open. The dashboard polls every 1.8 seconds. Use one active tab per demo.
5. Type an order question under AI support. The studio uses Ollama on 127.0.0.1:11434 with the installed qwen2.5:7b model. Start Ollama before launching the demo. To choose a different tool-capable model set TOMATO_OLLAMA. The model chooses a read-only tool. The server checks ownership and refreshes the authorized order after inference. The UI identifies the model or displays Local fallback on errors. Production can use the separately configured OpenAI provider.

The distance and ETA use remaining segment lengths and travel times on the three studio routes. They do not include live traffic. For arbitrary coordinates outside these routes the API keeps its geographic estimate. The bundled Leaflet release includes its [license](app/leaflet-LICENSE.txt). The cached tracks are derived from OpenStreetMap under ODbL. See [the route preparation script](scripts/roads.py) for source coordinates. For public deployment arrange an appropriate tile service and routing capacity. Do not send private delivery locations to public routing services.

The studio launcher binds to loopback only. It shares synthetic actors across tabs in one session. The local signing helper uses the same payment verifier as the webhook. Standard deployments keep the dashboard read-only behind an admin JWT and do not expose the studio endpoints. The order list shows the latest 100 orders.

### Local operator simulation

Run `python -m scripts.demo live` for automatic traffic or `python -m scripts.demo manual` for the guided Swagger flow. Use the URLs printed by the launcher.

Open the dashboard URL printed in the terminal. Copy only the value of `token` between the double quotes into Admin JWT and click Connect. Keep the terminal open. The live walkthrough creates 100 orders over ten minutes with five moving riders. Without the live argument the launcher creates ten orders in a short burst. Open orders disappear when delivered. When the simulation ends, all slots are released and riders go offline after 60 seconds. The API stays up. Refreshing the tab requires reconnecting with the same token. Use the API reference link for Swagger. Ctrl+C ends your session and discards its temporary demo database. For persistent storage and custom signing keys use the deployment below.

</details>

<details>
<summary><strong>Native development · Separate API and worker processes</strong></summary>

Use Python 3.13 and an empty PostgreSQL database with a role allowed to create tables. Create a virtual environment and run `python -m pip install -r requirements.txt`. Export DATABASE_URL (postgresql://user:password@localhost:5432/tomato), JWT_SECRET, WEBHOOK_SECRET and ENABLE_EVAL in both terminals. Native commands read the process environment directly. Use POSTGIS=1 only with the extension available and installation privileges. Otherwise native mode uses indexed latitude filtering and great-circle distance.

Run `python -m uvicorn app.main:app --port 8000` and `python -m app.worker` in separate terminals. The worker must stay running. Each process uses POOL_SIZE persistent connections (default 8). Set POOL_SIZE=2 for a single worker if needed. Budget for every replica and administrative connections.

</details>

## API reference

**Hosted base URL** · [https://tomato-live-murex.vercel.app](https://tomato-live-murex.vercel.app) · [Interactive schemas](https://tomato-live-murex.vercel.app/docs)

| Method | Endpoint | Access and purpose |
| --- | --- | --- |
| POST | `/api/eval/actors` | Evaluation flag required. Returns test IDs, JWTs and rider capacity. |
| POST | `/api/orders` | Customer · requires `Idempotency-Key` |
| GET | `/api/orders/{id}` | Authorized order details including `id`, `status` and `total` |
| POST | `/api/payments/webhook` | Mock provider · signed raw body and `X-Signature` |
| POST | `/api/orders/{id}/status` | Role and ownership checks on each transition |
| POST | `/api/riders/{id}/location` | Rider · latitude and longitude |
| GET | `/api/riders/{id}/offers` | Rider · pending offers |
| POST | `/api/riders/{id}/offers/{offerId}/accept` | Rider · claim a valid offer |
| GET | `/api/riders/{id}/route` | Rider · pickup and drop-off sequence |
| GET | `/api/orders/{id}/track` | Customer · authenticated SSE stream |
| POST | `/api/support/ask` | Customer · order ID and question |
| GET | `/health` | Public · database access and queue depth |

## Test access and API walkthrough

Use **Authorize** in Swagger with the actor token for the current step. Each JWT lasts 24 hours. Admin access is issued separately. No shared passwords are required.

<details>
<summary><strong>Expand for test actors, example requests, webhook signing and live tracking</strong></summary>

For a guided Swagger session run `python -m scripts.demo manual` in PowerShell. This starts a separate disposable server with no automatic traffic. Use its printed dashboard and docs URLs and create new actors on that server. Each demo has independent keys. After creating a customer order, paste its id into the terminal and enter the returned total. Within five minutes paste the generated X-Signature value and exact one-line JSON into POST /api/payments/webhook. Keep the terminal open for further payments. Type quit at the order prompt when finished. The helper only signs events for its own local database.

1. POST /api/eval/actors with this request. Keep each array's id and token. Rider entries include capacity. The first restaurant is at the provided coordinates.

```json
{"riders":2,"restaurants":1,"customers":1,"near":{"lat":12.9716,"lng":77.5946},"rider_capacity":2}
```

2. As the customer, POST /api/orders with header `Idempotency-Key: demo-001`. Replace the restaurant ID. The seeded catalog uses integer paise, meal-1 costs 25000 and drink-1 costs 5000. Save id and total. An identical retry returns the original creation snapshot. Fetch current state with GET /api/orders/{id}.

```json
{"restaurant_id":"REPLACE","items":[{"item_id":"meal-1","quantity":1}],"dropoff":{"lat":12.98,"lng":77.6}}
```

3. From a trusted terminal with WEBHOOK_SECRET set, run the following Python code with the returned order ID and total. Inside Compose run `docker compose exec api python` first.

```python
from scripts.simulate import signed
import httpx
o = {"id":"REPLACE","total":25000}
print(httpx.post("http://127.0.0.1:8000/api/payments/webhook", **signed(o)).json())
```

The provider sends `{"id":"evt1","type":"payment.succeeded","data":{"order_id":"REPLACE","amount":25000}}`. X-Signature contains t (Unix seconds) and v1 (hex HMAC-SHA256 over timestamp, dot and raw body), comma-separated. Tolerance is 300 seconds. Duplicate events return 409.

4. As restaurant, POST /api/orders/{id}/status with `{"status":"ACCEPTED"}`, then READY. As each rider POST /api/riders/{id}/location with `{"lat":12.9716,"lng":77.5946}` every five seconds. Poll GET /api/riders/{id}/offers. Use the first offer_id in POST /api/riders/{id}/offers/{offerId}/accept within 30 seconds. GET /api/riders/{id}/route shows pickups and ordered drops.
5. Follow the customer stream in a separate shell. Replace both placeholders. Use a fetch streaming client for browsers that need custom authorization headers.

```sh
curl -N -H "Authorization: Bearer CUSTOMER_TOKEN" http://localhost:8000/api/orders/ORDER_ID/track
```

6. POST /api/support/ask as the owning customer with `{"order_id":"REPLACE","question":"Why is it late?"}`. The assigned rider uses the status endpoint for PICKED_UP and DELIVERED. Observe ETA changes when moving the rider. The stream ends at delivery or cancellation.

</details>

## Verification

| Check | How to run or inspect |
| --- | --- |
| 22 regression and integration tests | `python -m scripts.demo test` with local PostgreSQL tools, or [PostGIS CI](https://github.com/khushiiii24/Tomato_Live/actions/workflows/tests.yml) |
| Dispatch races and load | [Simulator profiles and SQL checks](TESTING.md) for 200 and 300 orders with 100 riders |
| Public session isolation | [Dashboard checks](scripts/check_public.py) |
| Expiry, reassignment and ETA | [Stream probe](scripts/check_stream.py) with `CHECK_TIMEOUT=1`. Queue delivery can lag expiry, so a single immediate poll can miss reassignment. |
| AI routing and fallback | [Live model checks](scripts/check_llm.py) and [provider tests](tests/test_deploy.py) |
| Bonus features | [Batching and surge checks](scripts/check_bonus.py) and [rate-limit results](TESTING.md) |

> [!WARNING]
> Run database tests only against a disposable test database. The fixtures truncate tables. The live verification scripts create synthetic records.

## Deployment

The hosted demo uses Vercel Hobby, Vercel Queues and Neon PostgreSQL with PostGIS. The [hourly monitor](https://github.com/khushiiii24/Tomato_Live/actions/workflows/uptime.yml) checks the dashboard HTML and database-backed health endpoint through 31 January 2027 IST. A successful health check alone cannot confirm worker progress.

> [!IMPORTANT]
> Use synthetic data only. The contest signing secret is known to evaluators. Disable evaluation and public demo routes and rotate credentials before using the application outside the challenge.

1. Configure a dedicated Neon database as `DATABASE_URL`. Store `JWT_SECRET` and `WEBHOOK_SECRET` as sensitive production variables.
2. Review [Vercel settings](vercel.json) and the [queue subscriber configuration](pyproject.toml). Deploy the repository root with the Vercel CLI.
3. Set `BASE_URL`, `WEBHOOK_SECRET` and `EXPECT_AI_MODE=qwen` in a trusted shell. Run `python -m scripts.preflight` and then `python -m scripts.check_stream` with `CHECK_TIMEOUT=1` to check expiry and tracking.

For Docker hosting, run the API and worker continuously against the same database. Forward the authorization header and disable proxy buffering for SSE. See the [deployment checklist](PREDEPLOY.md).

---

[Architecture](ARCHITECTURE.md) · [Verification report](TESTING.md) · [AI usage log](AI_USAGE.md) · [OpenStreetMap contributors](https://www.openstreetmap.org/copyright) · [OSRM](https://project-osrm.org/) · [Leaflet license](app/leaflet-LICENSE.txt)

Code Owner - [Khushiiii24](https://github.com/khushiiii24)
