# Tomato Live predeployment audit

Local Docker Desktop verification passed with PostgreSQL 16.4, PostGIS 3.4.3, one API and two workers. All four containers reported healthy. The workers received no JWT, payment or OpenAI secrets. Docker Hub downloads failed, so this run used mirror.gcr.io images and locally cached Linux wheels. A clean build with the default upstream downloads remains unverified.

## Evidence

| Requirement | Local check |
|---|---|
| M1 | OpenAPI routes, Swagger, JWT roles, ownership, validation and error responses. Studio controls absent on the deployment API. |
| M2 | Repeated creation returns one order. Illegal transitions rejected, cancellation releases capacity. |
| M3 | Nearest rider and 60-second offline rules tested. A 5 km search over 10,000 synthetic locations used the loc_geo GiST index and returned 67 matches. |
| M4 and G1 | Parallel capacity and acceptance tests passed. A real late acceptance returned 409 after 31 seconds and the next rider completed delivery. |
| M5 | Customer SSE reported ETA changing from four minutes to one, then delivery. |
| M6 | Signed payment, payment gating, forgery, expired signatures and replay checks passed. Duplicate event returned 409. |
| M7 | Docker reached Ollama Qwen 2.5 7B. Tracking and delay questions selected get_tracking and classify_delay. The paid PLACED order retained an unknown delay cause. OpenAI and fallback were tested with mocks. |
| G2 | 100 moving riders completed 200 orders submitted over 60 seconds in 67.82 seconds including drain. READY to acceptance p95 was 1.14 seconds. |
| Bonus | At 20 ready orders the expanded radius reached a rider 7.2 km away. Two orders shared one pickup with two drops. Cancellation cleared the route. The 31st valid fixture request in one minute returned 429. Invalid payloads returned 422 before this limit. |

The evaluator-sized run submitted 300 orders over 120 seconds to 100 riders. All 300 arrived in 127.50 seconds including drain. READY request to accepted response p95 was 1.09 seconds. Across both runs and functional probes, SQL counted 503 accepted offers for 503 distinct orders, 501 deliveries and two accepted orders cancelled during the bonus check. No active or reserved slots, overbooked riders or retrying jobs remained. These measurements cover synthetic local traffic.

All 13 tests passed on a separate tomato_test database. Starlette warned about future TestClient dependency changes. Ruff lint and format checks passed.

## Reproduce in an isolated staging environment

Follow README setup with ENABLE_EVAL=1 and a dedicated database. Run each scenario separately. Allow 60 seconds for old riders to go offline before reusing an area. The bonus probe assumes the default 5 km radius and threshold of 20.

~~~sh
docker compose up --build -d --wait --scale worker=2
docker compose exec -T api python -m scripts.preflight
docker compose exec -T -e CHECK_TIMEOUT=1 api python -m scripts.check_stream
docker compose exec -T api python -m scripts.check_bonus
docker compose exec -T api python -m scripts.simulate --orders 200 --riders 100 --seconds 60 --lat 28.6139 --lng 77.209
docker compose exec -T api python -m scripts.simulate --orders 300 --riders 100 --seconds 120
~~~

## Deployment gates

- Select AI_PROVIDER=openai with AI_MODEL=gpt-4.1-mini and supply OPENAI_API_KEY privately to the API. Run the preflight command with -e EXPECT_AI_MODE=model before the service name. Alternatively use AI_PROVIDER=ollama, TOMATO_OLLAMA=qwen2.5:7b and OLLAMA_BASE_URL pointing to a reachable private model server. The default probe expects ollama. Auto mode alone does not guarantee inference. The probe rejects fallback. Never expose the model server publicly.
- Set the contest webhook value from the brief in the evaluation host's secret store. Use synthetic data only. Keep database and JWT secrets unique. Review the staged files and Git history for credentials, logs and environment files before pushing. Confirm the public repository creation date and genuine five-day commit history meet the brief.
- Verify the hosted HTTPS URL in incognito, rerun preflight with BASE_URL pointing at the public service, check SSE through the proxy and repeat load tests on the host. Verify exact tool names against the signed-in brief. Keep the service available through January 31. Confirm both links before submission because they lock.

The hosted Vercel checks are now recorded in TESTING.md. Hosted support uses EXPECT_AI_MODE=qwen. The OpenAI and Ollama instructions above apply to alternative deployments.
