# Tomato Live | Round 2 backend build plan

Based on the four dashboard screenshots. The public contest page shows registration information. Check the signed-in brief for any additional payload schemas or tool names before freezing OpenAPI. All technology choices, error codes, sample values and policies below are proposals unless explicitly identified as required.

## First working demonstration

Create a customer, restaurant and two riders. Send fresh coordinates for both. Place one order twice with the same key and show one ID. Show that restaurant acceptance fails before payment. Send a signed payment, accept the order and mark it READY. Let the closer rider time out. Show the next offer, reject the late acceptance, then accept with rider two. Stream movement, ask support about the order, pick up and deliver. Verify that the rider slot is free again.

## Architecture

```mermaid
flowchart LR
  C[Customer] --> A[FastAPI]
  R[Restaurant and riders] --> A
  P[Mock payment provider] --> A
  A --> D[(PostgreSQL and PostGIS)]
  D --> Q[Durable dispatch jobs]
  Q --> W[Independent worker]
  W --> D
  D --> S[Order events and SSE gateway]
  S --> C
  A --> T[Authorized support tools]
  T --> D
```

Use one Python repository and image with separate API and worker commands. Use SQLAlchemy, Alembic migrations, pytest, Docker Compose and CI. Organize app/ into auth, orders, payments, locations, dispatch, tracking, support and eval. Keep migrations/, tests/integration/ and scripts/simulate.py separate. One database keeps queue writes and order updates atomic. Measure contention before adding Redis.

## API contract

Keep these paths exactly. Use bearer JWT identity and check both role and ownership. Validate coordinate ranges, positive quantities, amounts, identifiers and enums. Return one error structure such as `{"error":{"code":"OFFER_EXPIRED","message":"Offer expired","request_id":"..."}}`. Document 401, 403, 404, 409 and 422 responses.

| Method and path | Required behavior and proposed implementation |
|---|---|
| POST /api/eval/actors | Enable by environment flag on evaluation deployment only. Create actors near the supplied point. Never mint admins here. |
| POST /api/orders | Customer supplies Idempotency-Key. Return at least id, status and total. |
| GET /api/orders/:id | Return authorized order snapshot with payment, assignment and ETA fields. |
| POST /api/orders/:id/status | Validate actor and transition while holding the order lock. |
| POST /api/riders/:id/location | Rider updates own lat and lng every 5 seconds. |
| GET /api/riders/:id/offers | Return only that rider's live offers as {"offers":[{"offer_id":"...","order_id":"..."}]}. |
| POST /api/riders/:id/offers/:offerId/accept | Accept only a live offer belonging to that rider. |
| POST /api/payments/webhook | Verify X-Signature against raw bytes. No customer JWT required. |
| GET /api/orders/:id/track | Owner-authorized text/event-stream with status, position and ETA. |
| POST /api/support/ask | Authorize order access before calling read-only tools. |
| GET /docs | Interactive OpenAPI with bearer auth, examples and errors. |

Evaluation fixture example

```json
{"riders":2,"restaurants":1,"customers":1,"near":{"lat":12.9716,"lng":77.5946},"rider_capacity":2}
```

Return arrays named riders, restaurants and customers. Every entry has id and token. Rider entries also include capacity.

Proposed create body if no additional schema is supplied

```json
{"restaurant_id":"rest-1","items":[{"item_id":"meal-1","quantity":2}],"dropoff":{"lat":12.98,"lng":77.6}}
```

Seed a documented test menu for evaluation restaurants if using this format. Compute total from trusted prices in integer minor units. Confirm units and input fields against any evaluator examples. For status use e.g. `{"status":"READY"}`. For support use `{"order_id":"o1","question":"Why is it late?"}`.

## Data and correctness

| Table | Important fields and constraints |
|---|---|
| actors, restaurants | Identity, role and restaurant pickup point |
| riders | Actor ID, capacity, reserved, active. Nonnegative counters with reserved + active <= capacity |
| rider_locations | Rider ID primary key, geography point with GiST index, server last_seen |
| orders | Customer, restaurant, dropoff, total, status, paid_at, assigned_rider_id, version |
| idempotency | Unique customer and key pair, normalized request hash, original response |
| payment_events | Unique provider event ID, order, amount, received time |
| offers | Rider, order, state, expires_at, round. Partial unique index on order for pending offers |
| assignments | Unique order ID, rider ID, started_at, released_at |
| dispatch_jobs | Kind, order, offer, due_at, attempts, unique deduplication key, due-time index |
| order_events | Order ID, increasing per-order sequence, kind, payload and time |

**Order lifecycle.** PLACED → ACCEPTED → READY → PICKED_UP → DELIVERED. Payment marks the order paid. Only the owning restaurant can accept after payment and mark ready. Rider offer acceptance records an assignment while status stays READY. Only the assigned rider can pick up and deliver. Proposed cancellation policy allows customer cancellation while PLACED and restaurant or audited admin cancellation before pickup. Cancel offers and release reservations or assignments in the same transaction. Terminal states cannot change. Record paid cancellations for refund review.

**Idempotency.** Claim the customer/key pair and create the order in one transaction. Concurrent retries wait for the winner and read the stored response. Reject a different payload under the same key with 409.

**Payment.** Expect `{"id":"evt1","type":"payment.succeeded","data":{"order_id":"o1","amount":25000}}`. Parse `X-Signature: t=<unix seconds>,v1=<hex digest>`. Use standard HMAC-SHA256 over timestamp, a literal dot and unmodified request bytes. Compare in constant time. Reject invalid signatures, stale or future timestamps outside a proposed five-minute tolerance, wrong amounts and unknown orders. Insert event and mark paid atomically. Reject replay without another effect, including a second event ID for an already paid order. Set the supplied test secret from screenshot 1 only in the isolated evaluation environment. Never use it with real payments.

## Dispatch algorithm

1. Commit READY, an order event and a dispatch job together. Return immediately. A worker claims due jobs using FOR UPDATE SKIP LOCKED in short transactions. A crash rolls back uncommitted work. Retry transient failures with bounded backoff and alert on repeated failures.
2. Lock the order. Exit if no longer READY, already assigned or already offered. Query PostGIS ST_DWithin around the restaurant, initially 5 km configurable. Exclude riders silent for 60 seconds or more, full riders and riders attempted this round. Sort by distance then rider ID.
3. Lock the candidate rider and recheck freshness and capacity. Reserve one slot, insert a pending offer and schedule expiry for 30 seconds later in one commit. If nobody qualifies, retry after a short delay. Start a new round after exhausting candidates.
4. Acceptance and expiry use the same lock order of order, offer, then rider. Recheck the database wall clock after acquiring locks. If expired, invalidate the offer, free the reservation once, enqueue redispatch and commit before returning 409. A delayed expiry job must check its exact offer ID and pending state.
5. On valid acceptance, atomically convert reserved to active, insert the unique assignment, update the order and append an event. Repeated acceptance by the winner returns the existing result. Delivery or cancellation releases active capacity exactly once. Reconcile counters against pending offers and active assignments in tests.

## Tracking and AI

Upsert one location per rider. Use server time for offline checks even if cleanup is delayed. Publish movement only to assigned orders. Use PostgreSQL notifications to wake SSE listeners after commit, with persisted events for reconnects and periodic catch-up. Subscribe before loading the snapshot, deduplicate by sequence, support Last-Event-ID and send heartbeats. Disable proxy buffering. Stop sharing rider coordinates at completion.

Before pickup, estimate rider-to-restaurant plus restaurant-to-dropoff distance. After pickup use only the remaining leg. Start with straight-line distance × 1.3 at 20 km/h plus a pickup allowance. Recompute on pings and transitions. Mark stale telemetry and return null when no reliable estimate exists. Label estimates clearly.

Proposed AI tools are get_order, get_tracking and classify_delay. Bind them to the authenticated order on the server. Use model tool calling for intent and validated structured output. Render status and ETA directly from tool results. Record operational categories such as awaiting_rider, restaurant_preparation, stale_location and unknown with evidence. Do not claim lateness without a promised time or defined threshold. On model failure return a factual template from the same tools. Never infer traffic from missing data.

## Five-day delivery and scoring

| Day | Deliverable | Proof |
|---|---|---|
| 1 | Public repo after unlock, migrations, JWT, fixtures, docs, early deployment | Incognito /docs and role isolation tests |
| 2 | Orders, payment, lifecycle | Concurrent duplicate creates yield one ID. Forged, replayed and mismatched payments fail |
| 3 | Locations, worker, reservations, expiry | Two workers race. Test late acceptance, cancellation, offline boundary and worker restart |
| 4 | SSE, ETA, AI tools, simulator | Reconnect during movement, verify cross-customer denial and unknown delay answers |
| 5 | Load run, fixes, docs, deployment checks | Save reproducible results and rehearse the demo |

Rubric totals 100 points. Dispatch earns 20, state and tracking earn 15 each, API, location, payment, AI and engineering earn 10 each. Bonus is listed as +30. Start with per-actor rate limiting and test normal simulator traffic. Only then consider compatible two-order routes and surge-aware radius expansion while preserving nearest eligible selection.

Run both 200 orders with 100 moving riders and 300 orders over 120 seconds with 100 riders. The latter averages 2.5 new orders/s and 20 pings/s. With capacity two, only 200 assignments can be active at once. Simulate deliveries and verify queued work drains. Also run a burst with simultaneous accepts. Record p95 READY-to-first-offer, acceptance latency, stream lag, backlog and failures. Require zero duplicate assignments and zero capacity violations throughout. Report unassigned orders too. A run that assigns nothing cannot demonstrate success.

## Submission gate

- [ ] Public GitHub repository created after 21 Dec at 12 AM per dashboard, with genuine commits across five days.
- [ ] README.md covers setup, .env.example, test access, feature status, AI usage log, simulator and measured results. ARCHITECTURE.md includes diagram, schema and trade-offs.
- [ ] Check repository and history for secrets. Configure deployment environment separately. Verify exact endpoint and tool names against the signed-in dashboard.
- [ ] Run migrations, keep API and worker always running, monitor health and worker heartbeat, test public HTTPS URL in incognito and keep it working through 31 January.
- [ ] Enter repo URL, live URL and three lines under 600 characters covering what works, implementation and next improvement. Use verified claims only. Review the authorship declaration personally and be ready to explain every line.
- [ ] Screenshot deadline is Sunday 27 December at 11:59 PM IST. Verify the live dashboard before submission. Links lock upon submission.
