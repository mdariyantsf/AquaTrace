import pandas as pd

from aquatrace.scoring import build_priority_table


def test_missing_measurements_remain_insufficient_evidence():
    stations = pd.DataFrame([{
        "station_id": "S-1",
        "station_name": "Station 1",
        "latitude": 0.0,
        "longitude": 0.0,
        "distance_to_flood_km": 0.0,
    }])

    result = build_priority_table(
        stations,
        pd.DataFrame()
    )

    assert (
        result.loc[0, "evidence_status"]
        == "Insufficient evidence"
    )

    assert result.loc[0, "record_count"] == 0

    assert (
        result.loc[0, "review_priority"]
        == "Higher review priority"
    )


def test_recent_records_reduce_freshness_points():
    stations = pd.DataFrame([{
        "station_id": "S-1",
        "station_name": "Station 1",
        "latitude": 0.0,
        "longitude": 0.0,
        "distance_to_flood_km": 0.0,
    }])

    measurements = pd.DataFrame([{
        "station_id": "S-1",
        "sample_date": "2026-12-01T00:00:00Z",
        "parameter": "pH",
        "value": 7.0,
        "unit": "pH",
        "source_file": "test.csv",
    }])

    result = build_priority_table(
        stations,
        measurements,
        as_of="2026-12-31T00:00:00Z"
    )

    assert result.loc[0, "freshness_points"] == 3

    assert (
        result.loc[0, "evidence_status"]
        == "Historical records available"
    )
