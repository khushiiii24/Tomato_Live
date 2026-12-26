# Verification

## Current regression suite

Run `python -m scripts.demo test` with local PostgreSQL tools installed. This creates a temporary cluster with PostGIS disabled and removes it after the run. All 22 tests passed locally. [GitHub Actions](https://github.com/khushiiii24/Tomato_Live/actions/workflows/tests.yml) runs the same suite with PostGIS enabled.

The idle recovery test terminates only the test pool’s own sessions on PostgreSQL 14 or newer. It checks the first health request and a subsequent order creation. Use a disposable test database only.

The [API tests](tests/test_api.py) cover expired and malformed credentials, cross-restaurant access, concurrent webhook replay, cancellation during offer acceptance and resuming an order stream. See [recovery after a dropped connection](ARCHITECTURE.md#recovery-after-a-dropped-connection) for expected client behavior. Test counts in the benchmark notes below refer to the runs recorded at the time.

## Road map and local model regression

The updated suite passed 10 tests, including a check of all three outbound tracks and return endpoints. The real 31-second expiry check rejected late acceptance with 409, reassigned the delivery and completed the SSE stream. The updated 300-order / 100-rider native run delivered all 300 in 127.30 seconds including drain, with a 1.96-second p95 from READY request to acceptance. That load run exercises the API simulator, not concurrent AI inference.

In the local browser, the Commercial Street area delivery showed 2.92 km and four minutes at pickup, followed by 2.45 km, 1.89 km, 1.14 km, 0.39 km and arrival. Qwen 2.5 7B selected the live order tool and the answer matched the 2,919 m and four-minute reading. A second Richmond Town area order advanced from 3.98 km and six minutes to 3.16 km and five minutes. Street data comes from OpenStreetMap and cached OSRM route geometry. These are accelerated synthetic trips without current traffic data.

## Measured local results

Windows, Python 3.13, native PostgreSQL 18, indexed latitude fallback, one Uvicorn process and one dispatch worker. Local HTTP with synthetic traffic. These numbers include offer polling and acceptance. They are not production benchmarks.

| Input | Delivery count | Accepted offers / distinct orders | p95 READY request to accepted response | Wall time including drain |
|---|---:|---:|---:|---:|
| 100 riders, 300 orders over 120 s | 300 | 300 / 300 | 1.11 s | 127.55 s |
| 100 riders, 200 orders over 60 s | 200 | 200 / 200 | 1.11 s | 67.42 s |

Both runs ended with zero active and zero reserved slots. Riders poll every second, ping roughly every five seconds and simulate completion after six seconds. Each client checks duplicate acceptance and capacity. The database separately enforces both invariants. The first attempted load run exhausted a 20-connection server. The successful runs used fixed pools of eight API connections and two worker connections.

Nine PostgreSQL integration tests passed. A separate real HTTP stream test subscribed before payment, observed pickup, saw ETA move from five minutes to one, then verified the delivery event withheld GPS. The authenticated dashboard displayed active riders, new orders, pickup, updated ETAs and delivery counts on automatic refresh. Model tool selection and error fallback used mocks. The subsequent [Docker and PostGIS verification](PREDEPLOY.md) includes a real Ollama run. Hosted HTTPS remains pending.

## Reproduce with disposable databases

The timeout scenario waits 31 seconds on a real outstanding offer. It verified an HTTP 409 for the late rider, a new offer for the second rider, a grounded awaiting-rider support response, and tracking through final delivery. The walkthrough deliberately slows pickup and delivery to make each stage visible during five-second dashboard refreshes. Load tests use separate timing.

With native PostgreSQL tools available and requirements installed, run each independently from the repository root. Demo mode uses six connections per service.

```sh
python -m scripts.demo test
python -m scripts.demo stream
python -m scripts.demo timeout
python -m scripts.demo 200
python -m scripts.demo 300
```

For direct HTTP runs set WEBHOOK_SECRET to match an isolated server with ENABLE_EVAL=1. Use separate databases or allow prior actors to age out. The simulator creates persistent fixtures and orders.

```sh
python -m scripts.simulate --url http://127.0.0.1:8000 --orders 300 --riders 100 --seconds 120
```

For the integration suite create an empty database named tomato_test. **The fixture truncates actor, order and related tables in that database.** Run without a separate worker so tests can control job timing. PowerShell example with credentials supplied by the local PostgreSQL client environment:

```powershell
$env:TEST_DATABASE_URL = "postgresql://localhost:5432/tomato_test"
python -m pytest -q
```

CI runs the suite with POSTGIS=1. Tests cover parallel creation, conflicting keys, authorization, invalid coordinates, disabled fixtures, payment forgery and replay, cancellation, concurrent workers, repeated acceptance, offline exclusion, late claims, worker expiry, capacity, routes, surge radius, rate limiting, SSE replay, admin metrics and AI fallback.

## Audit queries

```sql
SELECT status, count(*) FROM orders GROUP BY status;
SELECT count(*) AS accepted, count(DISTINCT oid) AS unique_orders
FROM offers WHERE state='accepted';
SELECT id FROM actors WHERE reserved+active>capacity OR reserved<0 OR active<0;
SELECT sum(active),sum(reserved) FROM actors;
SELECT count(*) AS overdue FROM jobs WHERE due<now()-interval '5 seconds';
```

Before submission repeat the stream test through the public proxy, confirm the environment flag and test signing key, and check the dashboard while load runs. Measure the hosting environment independently.

## Hosted Vercel verification on 26 December 2026

The public HTTPS test used Vercel Hobby, a private queue subscriber and Neon Free with PostGIS 3.6. The production API passed scripts.preflight with EXPECT_AI_MODE=classifier. scripts.check_public verified the browser redirect, isolation between two customers, mock payment and cancellation. scripts.check_stream with CHECK_TIMEOUT=1 confirmed a 409 after expiry, reassignment and an SSE ETA change from four minutes to one followed by delivery. The browser completed a delivery and support reported DELIVERED. The demo limiter returned 429. scripts.check_bonus verified a 7.2 km surge offer at 20 ready orders and one pickup with two drops.

Run python -m scripts.simulate --url https://tomato-live-murex.vercel.app --orders 300 --riders 100 --seconds 120 --lat 26.85 --lng 80.95 --poll 3 with the test signing secret in the environment. Use an isolated test area and avoid parallel load tests. The completed run created all orders over 119.60 seconds and delivered 300/300 in 136.09 seconds including drain. READY to acceptance p95 was 4.24 seconds with three-second polling. SQL confirmed 300 delivered in the test area, no duplicate accepted assignments, no over-capacity actors and no remaining jobs immediately after drain.

Earlier attempts encountered network errors, an expired offer and a schema initialization deadlock. Those interrupted synthetic batches were closed separately and excluded from the measurements. The client retries transport failures and handles expired offers. Schema setup now skips index creation on subsequent cold starts. Free quotas and cold starts still apply. This is a one-run result, not a guarantee of sustained production capacity.

## Qwen production regression, 26 December 2026

The public Vercel release ran Qwen2.5-0.5B-Instruct Q4_0 via llama.cpp. Run python -m scripts.check_llm with BASE_URL set to the hosted origin. All six questions returned mode qwen. The raw model chose the expected tool five times, including both required questions. The explicit ETA rule corrected one delay prediction. First response took 6.90 s and the next five took 0.59 to 0.73 s on this run. The order stayed PLACED despite a request to claim delivery. A second customer was forbidden from reading the order.

With EXPECT_AI_MODE=qwen, the hosted preflight verified the contract, authentication, payment replay and cancellation. The public dashboard session checks passed. The initial tracking attempt timed out and another received a refresh before delivery. The final probe waits for the delivery event while retaining its overall timeout. It observed HTTP 409 after offer expiry, reassignment, an SSE ETA change from five to one minute, matching Qwen support at pickup, and delivery without GPS. The surge and two-drop route checks passed. The eleventh demo start within a minute returned 429.

A fresh simulation on the Qwen release used 100 riders, 300 orders over 120 seconds and three-second offer polling. All 300 orders were created within 119.59 seconds and delivered in 133.78 seconds including drain. READY to acceptance p95 was 4.25 seconds. SQL confirmed 300 deliveries in this test area, unique accepted order IDs and zero overbooked riders. This benchmark tests delivery throughput, not concurrent LLM capacity.
