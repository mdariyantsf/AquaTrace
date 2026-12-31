import json

from aquatrace.ingest import (
    find_column,
    load_flood_geojson
)


def test_loads_polygon_geojson():
    geo = {
        "type": "FeatureCollection",
        "features": [{
            "type": "Feature",
            "properties": {"source": "test"},
            "geometry": {
                "type": "Polygon",
                "coordinates": [[
                    [0, 0],
                    [1, 0],
                    [1, 1],
                    [0, 1],
                    [0, 0]
                ]]
            },
        }],
    }

    geom, props = load_flood_geojson(
        json.dumps(geo).encode()
    )

    assert geom.area > 0
    assert props[0]["source"] == "test"


def test_column_discovery():
    assert (
        find_column(
            ["Station_ID", "LATITUDE"],
            "station_id"
        )
        == "Station_ID"
    )

    assert (
        find_column(
            ["Station_ID", "LATITUDE"],
            "latitude"
        )
        == "LATITUDE"
    )
