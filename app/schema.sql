CREATE TABLE IF NOT EXISTS actors(
 id text PRIMARY KEY, role text NOT NULL, lat float8, lng float8,
 capacity int NOT NULL DEFAULT 0, reserved int NOT NULL DEFAULT 0, active int NOT NULL DEFAULT 0,
 CHECK(reserved>=0 AND active>=0 AND reserved+active<=capacity)
);
CREATE TABLE IF NOT EXISTS locations(
 rider text PRIMARY KEY REFERENCES actors, lat float8 NOT NULL, lng float8 NOT NULL,
 seen timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX IF NOT EXISTS loc_lat ON locations(lat);
CREATE TABLE IF NOT EXISTS orders(
 id text PRIMARY KEY, customer text REFERENCES actors, restaurant text REFERENCES actors,
 lat float8 NOT NULL, lng float8 NOT NULL, total bigint NOT NULL CHECK(total>0),
 status text NOT NULL DEFAULT 'PLACED', paid boolean NOT NULL DEFAULT false,
 rider text REFERENCES actors, idem text NOT NULL, body jsonb NOT NULL,
 created timestamptz DEFAULT now(), ready timestamptz, cycle int DEFAULT 0,
 UNIQUE(customer,idem)
);
CREATE INDEX IF NOT EXISTS pending ON orders(status, rider);
CREATE TABLE IF NOT EXISTS payments(id text PRIMARY KEY, oid text UNIQUE REFERENCES orders);
CREATE TABLE IF NOT EXISTS offers(
 id text PRIMARY KEY, oid text REFERENCES orders, rider text REFERENCES actors,
 state text DEFAULT 'pending', expires timestamptz DEFAULT clock_timestamp()+interval '30 seconds',
 cycle int, batch boolean, surge boolean
);
CREATE UNIQUE INDEX IF NOT EXISTS one_offer ON offers(oid) WHERE state IN ('pending','accepted');
CREATE INDEX IF NOT EXISTS rider_offers ON offers(rider,state);
CREATE TABLE IF NOT EXISTS jobs(
 id bigserial PRIMARY KEY, oid text REFERENCES orders, offer text REFERENCES offers,
 due timestamptz DEFAULT clock_timestamp(), attempts int DEFAULT 0
);
CREATE INDEX IF NOT EXISTS due_jobs ON jobs(due);
CREATE TABLE IF NOT EXISTS events(
 id bigserial PRIMARY KEY, oid text REFERENCES orders, data jsonb NOT NULL, at timestamptz DEFAULT now()
);
CREATE INDEX IF NOT EXISTS order_history ON events(oid,id);
CREATE TABLE IF NOT EXISTS limits(
 actor text PRIMARY KEY, bucket bigint, hits int
);
CREATE TABLE IF NOT EXISTS demo_members(
 actor text PRIMARY KEY REFERENCES actors, owner_id text NOT NULL REFERENCES actors
);
CREATE INDEX IF NOT EXISTS demo_owner ON demo_members(owner_id);
