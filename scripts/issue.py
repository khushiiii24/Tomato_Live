"""Trusted operator CLI to provision a single actor. Never expose this as a public route."""

import argparse
import json

from app import db
from app.main import Point, token

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("role", choices=["admin", "customer", "restaurant", "rider"])
    parser.add_argument("--lat", type=float, default=12.9716)
    parser.add_argument("--lng", type=float, default=77.5946)
    parser.add_argument("--capacity", type=int, choices=range(1, 11), default=2)
    args = parser.parse_args()
    point = Point(lat=args.lat, lng=args.lng)
    db.init()
    actor = db.uid()
    with db.transaction() as c:
        c.execute(
            "INSERT INTO actors(id,role,lat,lng,capacity) VALUES(%s,%s,%s,%s,%s)",
            (
                actor,
                args.role,
                point.lat,
                point.lng,
                args.capacity if args.role == "rider" else 0,
            ),
        )
    print(json.dumps({"id": actor, "token": token(actor, args.role)}))
