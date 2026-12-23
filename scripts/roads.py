"""Build the studio's reusable road tracks using public, synthetic demo stops."""

import json
from pathlib import Path

import httpx

stops = [(77.5946, 12.9716), (77.609, 12.983), (77.605, 12.966), (77.579, 12.979)]
points = [stops[0], stops[1], stops[0], stops[2], stops[0], stops[3], stops[0]]
url = "https://router.project-osrm.org/route/v1/driving/" + ";".join(
    f"{x},{y}" for x, y in points
)
if __name__ == "__main__":
    data = (
        httpx.get(
            url,
            params={
                "steps": "false",
                "geometries": "geojson",
                "overview": "full",
                "annotations": "duration,distance",
            },
            headers={"User-Agent": "TomatoLive-demo-route-preparation/1.0"},
            timeout=30,
        )
        .raise_for_status()
        .json()
    )
    tracks = []
    full = data["routes"][0]["geometry"]["coordinates"]
    print(
        len(full),
        sum(len(l["annotation"]["duration"]) for l in data["routes"][0]["legs"]),
    )
    start = 0
    for leg in data["routes"][0]["legs"]:
        a = leg["annotation"]
        coords = full[start : start + len(a["duration"]) + 1]
        start += len(a["duration"])
        assert len(coords) == len(a["duration"]) + 1
        tracks.append(
            {
                "points": [[lat, lng] for lng, lat in coords],
                "seconds": a["duration"],
                "meters": a["distance"],
            }
        )
        print(coords[0], coords[-1], len(coords), leg["duration"], leg["distance"])
    Path("app/tracks.json").write_text(json.dumps(tracks, separators=(",", ":")))
