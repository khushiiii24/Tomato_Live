from app.domain import TRACKS, road_estimate, road_estimate_return


def point(pair):
    return {"lat": pair[0], "lng": pair[1]}


def test_road_eta():
    assert len(TRACKS) == 6
    for outward, back in zip(TRACKS[::2], TRACKS[1::2], strict=True):
        start, end = outward["points"][0], outward["points"][-1]
        assert back["points"][0] == end and back["points"][-1] == start
        for route in [outward, back]:
            assert (
                len(route["points"])
                == len(route["meters"]) + 1
                == len(route["seconds"]) + 1
            )
        durations = [road_estimate(point(p), point(end))[0] for p in outward["points"]]
        assert durations == sorted(durations, reverse=True)
        assert durations[0] > 60 and durations[-1] == 0
        assert road_estimate_return(point(end))[0] > 60
        assert road_estimate(point([0, 0]), point(end)) is None
