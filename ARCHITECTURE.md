# Tomato Live architecture

```mermaid
flowchart LR
  C[Customer] -->|JWT| A[FastAPI]
  R[Restaurant and rider] -->|JWT| A
  P[Mock provider] -->|Signed raw body| A
  A --> D[(PostgreSQL)]
  D -->|Due jobs| W[Worker processes]
  W -->|Offers and reservations| D
  D -->|Order events| A
  A -->|SSE| C
  A --> T[Support tools]
  T -->|Optional intent routing| M[Model]
  O[Operator] -->|Admin JWT| A
```

## Data model

```mermaid
erDiagram
    ACTORS ||--o| LOCATIONS : pings
    ACTORS ||--o{ ORDERS : participates
    ACTORS ||--o{ OFFERS : receives
    ORDERS ||--o| PAYMENTS : settles
    ORDERS ||--o{ OFFERS : dispatches
    ORDERS ||--o{ JOBS : schedules
    ORDERS ||--o{ EVENTS : publishes
    OFFERS o|--o| JOBS : expires
```

[Schema](app/schema.sql) is the initial idempotent bootstrap, serialized with a transaction advisory lock. Future schema changes need explicit migrations. Orders embed the validated cart and idempotency key. One nullable rider field records the assignment. A partial unique index permits only one pending or accepted offer for each order. Actors hold capacity counters with database checks. The limits table stores one minute bucket per subject and scope.

## Transaction boundaries

1. A unique (customer, idem) insert prevents duplicate orders. Conflict checks compare normalized request bodies and replay the initial event. Payment inserts enforce both unique event ID and unique order ID. A successful payment leaves PLACED unchanged until the restaurant accepts.
2. PLACED → ACCEPTED → READY belongs to the restaurant. READY → PICKED_UP → DELIVERED belongs to the assigned rider. Customer cancellation is limited to PLACED. Restaurant and admin may cancel before pickup. CANCELLED and DELIVERED are terminal. Paid cancellations require manual refund review.
3. READY and its job commit together. Workers claim due jobs with FOR UPDATE SKIP LOCKED, lock the order and check current status. No network call runs inside a dispatch transaction. A rollback restores the job. A savepoint allows failed work to retry with up to 30 seconds of backoff. Expiry jobs for closed orders become harmless no-ops.
4. Search from restaurant coordinates within RADIUS_KM (5 by default). When the citywide unassigned READY backlog reaches SURGE_THRESHOLD (20), double the radius. Exclude stale, full and already attempted riders. Sort by great-circle distance and stable ID. Lock the rider and recheck availability. Increment reserved, create a pending offer and schedule expiry for 30 seconds. Retry after two seconds and reset attempted riders if candidates are exhausted.
5. Acceptance locks order, offer and rider. After lock waits it checks wall time and freshness. Late acceptance releases the slot and commits redispatch before returning 409. An earlier expiry worker may already have closed the offer. Valid acceptance transfers reserved to active. Duplicate acceptance by the winner is idempotent. Terminal transitions release capacity once. No automatic reassignment occurs after pickup on lost GPS.
6. A compatible second order from the same restaurant within 1.5 km of the first drop is flagged as a batch when the first is already assigned and awaiting pickup. The live route groups outstanding same-restaurant pickups, then greedily selects the closest feasible stop. Separate orders still obey capacity. Route optimization and ETA use straight-line approximations.

## Location and tracking

PostGIS uses a GiST geography index and ST_DWithin. Native fallback prefilters by latitude. Both paths refine distances in Python. A rider sends one ping per five seconds, so 100 moving riders generate roughly 20 writes/s. One latest-location row per rider limits the size of the spatial index. At 60 seconds without a ping the rider is ineligible.

Writes append snapshots to affected active orders while holding order locks. SSE reads persisted event IDs in sequence, polls twice a second without holding a connection between reads, and refreshes snapshots every ten seconds. Last-Event-ID enables replay. Terminal snapshots omit coordinates. ETA uses distance × 1.3 at 20 km/h plus two minutes before pickup. Missing or stale GPS yields no ETA. No traffic feed is assumed.

## Recovery after a dropped connection

Before handing a connection to application code, the pool probes new connections and connections idle for at least 60 seconds. It discards broken sockets and tries up to one full pool plus a replacement. A database outage can still fail a request. The pool never retries application SQL.

A timeout can happen after a database commit. Check the order before repeating a state change.

| Interrupted operation | How to recover |
| --- | --- |
| Create order | Retry with the same customer, request body and `Idempotency-Key`. A changed payload with that key returns 409. A new key can create a second order. |
| Payment callback | Concurrent copies of one valid event produce one payment and one payment update. A 409 alone does not prove payment succeeded. Check the authorized order's `paid` field and reconcile the event ID and amount before taking further action. |
| Rider accepts while the restaurant cancels | The order lock serializes the changes. Acceptance can succeed first or return 409 after cancellation. Cancellation releases the active slot or pending reservation. Refresh the order before pickup. |
| Tracking disconnects | Reconnect to `GET /api/orders/{id}/track` with the customer's bearer token and the last processed SSE ID in `Last-Event-ID`. Keep a separate cursor per order. The server replays later events for that order. Without a cursor, or when already caught up, it sends a snapshot. Stop reconnecting after `DELIVERED` or `CANCELLED`. |

The [API integration tests](tests/test_api.py) exercise these cases against a disposable database. They also check that expired credentials and another restaurant's token cannot grant access to protected operations.

## Limits and trade-offs

- One database simplifies consistency. High subscriber counts will need event fan-out, retention policies for historical coordinates, and fewer per-stream queries. At scale partition events, benchmark spatial queries and add a wake-up channel while keeping replay durable.
- Rate limits are fixed windows per authenticated subject, plus 30 support calls per customer and 30 fixture requests per client IP per minute. Fixed windows allow boundary bursts. The public evaluation fixture is for synthetic environments only.
- Operational delay labels are observed stages, not verified causes of lateness. No promised delivery deadline is available. The model can select only a server-defined tool and cannot supply a replacement order ID. Rendering always uses an authorized snapshot.
- Monitor pending job age, retries, stale riders, database connection use and open streams. The health route checks database availability and queue size. It does not certify worker liveness. Compose probes a separate worker heartbeat with a 30-second freshness limit. Use process supervision and an end-to-end canary.

## Hosted runtime

Vercel deploys index.py and a separate private Python subscriber. On READY the API inserts a SQL job and publishes its order ID while holding the order lock. The subscriber waits for that transaction and processes a due job with the same locking and capacity checks as the Docker worker. A rollback leaves no job. A failed publish aborts READY. The subscriber schedules a delayed wake for expiry or another search. Only the database decides if an offer is still valid. Delivery can lag expiry, and a late acceptance still fails. Backoff reaches 60 seconds after repeated unsuccessful searches. A prolonged outage or exhausted quota may require draining persisted jobs with the standalone worker.

The schema marker avoids repeated DDL on cold starts. Bump its version with schema changes and provide migrations where needed. Browser demos are grouped by synthetic customer in demo_members. Rider selection, orders, feed and mock payment enforce that boundary. Streams can reconnect with Last-Event-ID when the host ends a function. Dashboard polling pauses after two idle minutes or when hidden. Hosting quotas, network latency, database wakeups and map availability affect the demo.


## Embedded Qwen inference

The Python function imports llama.cpp lazily on support requests. A process lock serializes inference and protects the model cache. The worker does not load model weights. The first download goes to temporary storage and must match the pinned digest before use. After a load or inference error, the process falls back to the intent classifier for 60 seconds. A request waiting over eight seconds for the lock also falls back. The model sees the question and fixed examples. The grammar permits only tracking, delay or payment. Domain rules resolve conflicting explicit words. The server refreshes the authorized snapshot, evaluates read-only tools and renders the answer. The response reports which path ran. No model output can change the authorized order ID or initiate a write.
