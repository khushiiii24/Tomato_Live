# Tomato Live

[![Integration tests](https://github.com/khushiiii24/Tomato_Live/actions/workflows/tests.yml/badge.svg?branch=master)](https://github.com/khushiiii24/Tomato_Live/actions/workflows/tests.yml) ![Python 3.13](https://img.shields.io/badge/Python-3.13-3776AB) [![Hosted on Vercel](https://img.shields.io/badge/Hosted_on-Vercel-black)](https://tomato-live-murex.vercel.app/health)

Tomato Live assigns ready orders to nearby riders, tracks deliveries on a live map and answers customer questions using verified order data.

**[Run the demo](https://tomato-live-murex.vercel.app/dashboard)** · [Swagger API](https://tomato-live-murex.vercel.app/docs) · [Architecture](ARCHITECTURE.md) · [Test results](TESTING.md) · [AI usage](AI_USAGE.md)

## Evaluate Tomato Live in two minutes

1. Open the dashboard and click **Run demo**. No login is required. Keep the tab visible. Reloading creates a new demo session.
2. Follow the timeline through payment and restaurant acceptance. At `READY`, the dispatch worker offers the order to a nearby rider with available capacity.
3. After pickup, watch the rider move on the map and the ETA change. Ask **Where is my order?** and compare the answer with the timeline.
4. Ask **Why is it late?** If there is no verified reason, support should say so. After delivery, ask for the status again.
5. Use the manual controls to step through another order, or follow the [API walkthrough](#test-access-and-api-walkthrough) with separate customer, restaurant and rider tokens.

**Hosted benchmark.** With 100 simulated riders, all 300 orders were created in 119.59 seconds and delivered in 133.78 seconds including the final deliveries. The 95th percentile from `READY` to rider acceptance was 4.25 seconds. The [database checks](TESTING.md) found no duplicate assignments or overbooked riders in that run.

## Challenge requirements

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

## Hosted challenge demo

The public dashboard provisions a synthetic customer, a restaurant and five riders. The [admin view](https://tomato-live-murex.vercel.app/dashboard?admin) requires an admin JWT.

Use https://tomato-live-murex.vercel.app as the API base. FastAPI runs on Vercel Hobby with Vercel Queues for dispatch, Neon Free PostgreSQL with PostGIS for location queries and an embedded Qwen2.5-0.5B-Instruct LLM with a Naive Bayes fallback. It accepts only synthetic data. The contest webhook secret is intentionally known to evaluators. Do not send real transactions. Private local studio routes stay disabled.

For a new deployment connect a dedicated Neon database as DATABASE_URL, set JWT_SECRET and WEBHOOK_SECRET as sensitive production variables and deploy the repository root with the Vercel CLI. The public simulation and evaluation flags in vercel.json are for this challenge only. Remove them for any non-contest deployment. The Python manifest includes the queue subscriber. Set BASE_URL, WEBHOOK_SECRET and EXPECT_AI_MODE=qwen in a trusted shell to run python -m scripts.preflight. Run python -m scripts.check_stream with CHECK_TIMEOUT=1 to verify expiry and tracking. Do not point pytest at the live database.

### Hosted support

The public API runs the [Qwen2.5-0.5B-Instruct Q4_0 model](https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct-GGUF) on the function CPU. No inference API key is needed. The first request on a new instance downloads about 429 MB from the pinned revision and verifies the SHA-256 digest. Allow extra time for cold starts. Free hosting quotas still apply.

Try **Where is my order?** and **Why is it late?** on a selected order. The returned mode is `qwen` after successful inference or `classifier` on fallback. The API exposes the model's proposed tool in `model_tool`, the first executed tool in `tools[0]` and any correction in `routing_adjusted`. The model selects a topic. Only server code reads order data and writes the final answer.

Run `python -m scripts.check_llm` with BASE_URL set to the public site to check model identity, ownership and grounded tool choices. This creates synthetic demo sessions. Vercel installs llama-cpp-python via pyproject.toml. For standalone Qwen mode install those dependencies with uv on a compatible CPU and set AI_PROVIDER=qwen. The default requirements.txt and Docker profile keep the separate Ollama, OpenAI and local options.

## Interactive dispatch dashboard

Run `python -m scripts.demo studio` in the project folder. Open the printed dashboard URL (normally http://127.0.0.1:8010/dashboard). This isolated mode uses the installed PostgreSQL tools and a temporary database. It needs no Docker, API keys, Swagger or token entry. Use only synthetic data. Keep the terminal and dashboard open. Ctrl+C discards the session.

1. The studio starts with five simulated riders and one unpaid order. Choose **Run demo** to play one delivery. Pause to take over at any stage.
2. For manual testing choose **New order**, select a meal, quantity and destination, and place it. Use the orange button to confirm the mock payment, accept at the restaurant, and mark food ready. The actual queue worker selects a rider. Accept within 30 seconds or watch the next offer appear.
3. Confirm pickup, use **Move rider closer** to send GPS changes, then mark delivered. Each milestone uses a stored event timestamp. Ask support for a status or delay explanation. Select an order in the list to see its history. Cancel before pickup to release capacity.
4. Zoom and drag the Leaflet map or use the recenter button. Street tiles come from [OpenStreetMap contributors](https://www.openstreetmap.org/copyright) and require internet access. Three central Bengaluru destinations use cached outbound and return driving routes from [OSRM](https://project-osrm.org/). The demo accelerates simulated rider movement along these roads. GPS heartbeats run every five seconds with the dashboard open. The dashboard polls every 1.8 seconds. Use one active tab per demo.
5. Type an order question under AI support. The studio uses Ollama on 127.0.0.1:11434 with the installed qwen2.5:7b model. Start Ollama before launching the demo. To choose a different tool-capable model set TOMATO_OLLAMA. The model chooses a read-only tool. The server checks ownership and refreshes the authorized order after inference. The UI identifies the model or displays Local fallback on errors. Production can use the separately configured OpenAI provider.

The distance and ETA use remaining segment lengths and travel times on the three studio routes. They do not include live traffic. For arbitrary coordinates outside these routes the API keeps its geographic estimate. The bundled Leaflet release includes its [license](app/leaflet-LICENSE.txt). The cached tracks are derived from OpenStreetMap under ODbL. See [the route preparation script](scripts/roads.py) for source coordinates. For public deployment arrange an appropriate tile service and routing capacity. Do not send private delivery locations to public routing services.

The studio launcher binds to loopback only. It shares synthetic actors across tabs in one session. The local signing helper uses the same payment verifier as the webhook. Standard deployments keep the dashboard read-only behind an admin JWT and do not expose the studio endpoints. The order list shows the latest 100 orders.

## Quick local demo on Windows

From this folder run `python -m scripts.demo live`. On this machine the required Python packages and PostgreSQL 18 are installed. On another machine install requirements.txt and put PostgreSQL tools on PATH or set PG_BIN to their directory. Run as a regular user. The app prefers port 8000 and prints an alternate URL if that port is busy.

Open the dashboard URL printed in the terminal. Copy only the value of `token` between the double quotes into Admin JWT and click Connect. Keep the terminal open. The live walkthrough creates 100 orders over ten minutes with five moving riders. Without the live argument the launcher creates ten orders in a short burst. Open orders disappear when delivered. When the simulation ends, all slots are released and riders go offline after 60 seconds. The API stays up. Refreshing the tab requires reconnecting with the same token. Use the API reference link for Swagger. Ctrl+C ends your session and discards its temporary demo database. For persistent storage and custom signing keys use the deployment below.

## Start with Docker Compose

1. Copy `.env.example` to `.env`. Fill in independent random values for POSTGRES_PASSWORD (URL-safe), JWT_SECRET (at least 32 characters) and WEBHOOK_SECRET. Generate each with `python -c "import secrets; print(secrets.token_hex(32))"`. Leave AI credentials blank for local tool routing.
2. For an isolated demo set ENABLE_EVAL=1. For the contest deployment use the exact test webhook value provided in the signed-in brief. Anyone with that known value can sign mock events. Use synthetic data only.
3. Run `docker compose up --build -d`, then `docker compose ps` and `docker compose logs worker`. Schema initialization runs automatically. PostGIS is enabled in Compose.
4. Open [Swagger](http://localhost:8000/docs), [health](http://localhost:8000/health) and [dispatch dashboard](http://localhost:8000/dashboard). Provision a dashboard token with `docker compose exec api python -m scripts.issue admin`. Paste only its token into the dashboard. Keep it private.
5. Run `docker compose exec api python -m scripts.simulate --orders 10 --riders 5 --seconds 10` and watch the dashboard. Use a fresh demo database or wait 60 seconds for previous simulated riders to go offline. Stop with `docker compose down`. The named volume retains data.

## Native development

Use Python 3.13 and an empty PostgreSQL database with a role allowed to create tables. Create a virtual environment and run `python -m pip install -r requirements.txt`. Export DATABASE_URL (postgresql://user:password@localhost:5432/tomato), JWT_SECRET, WEBHOOK_SECRET and ENABLE_EVAL in both terminals. Native commands read the process environment directly. Use POSTGIS=1 only with the extension available and installation privileges. Otherwise native mode uses indexed latitude filtering and great-circle distance.

Run `python -m uvicorn app.main:app --port 8000` and `python -m app.worker` in separate terminals. The worker must stay running. Each process uses POOL_SIZE persistent connections (default 8). Set POOL_SIZE=2 for a single worker if needed. Budget for every replica and administrative connections.

## Test access and API walkthrough

For a guided Swagger session run `python -m scripts.demo manual` in PowerShell. This starts a separate disposable server with no automatic traffic. Use its printed dashboard and docs URLs and create new actors on that server. Each demo has independent keys. After creating a customer order, paste its id into the terminal and enter the returned total. Within five minutes paste the generated X-Signature value and exact one-line JSON into POST /api/payments/webhook. Keep the terminal open for further payments. Type quit at the order prompt when finished. The helper only signs events for its own local database.

Use the Swagger Authorize button with the relevant JWT for each step. Tokens last 24 hours. There are no shared passwords. For isolated provisioning without the fixture route, run `python -m scripts.issue customer` or substitute restaurant, rider or admin. A newly provisioned rider must send a ping.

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

## Feature status and deployment

See the [Docker verification report and deployment checklist](PREDEPLOY.md) for measured results and provider settings.

- M1–M6 implemented with JWT ownership checks, transactional order lifecycle, location indexing, worker dispatch, SSE and payment validation. All HTTP errors use an error envelope. Inspect /openapi.json for request schemas.
- M7 uses embedded Qwen on Vercel with a local classifier fallback. Other deployments can select a read-only tool via AI_PROVIDER=openai or AI_PROVIDER=ollama. Auto mode without a configured model uses local intent rules. Provider errors fall back to local tools. Only question text is sent to the model. Do not put sensitive data in it.
- Both simulator profiles and parallel integration tests are included. Bonus features include grouped pickup routes, backlog-based radius expansion and PostgreSQL fixed-window rate limits.
- For self-hosting with Docker, deploy the image as an always-on HTTPS web service and a continuous worker against one durable database. Set env vars in the host's secret store. Configure a reverse proxy to forward Authorization, disable SSE buffering and allow long connections. Review logs for worker errors and queue age. Restrict the admin token, disable evaluation outside the contest and rotate all demo credentials afterwards.
- Before submission verify the public URL in incognito, required tool names and any additional payload examples from the participant dashboard. Keep the service online through 31 January. Push only reviewed source and genuine commits to a qualifying public repo. The hosted demo uses a separate synthetic database.
