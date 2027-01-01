
import pandas as pd

from aquatrace.scoring import build_priority_table


def make_station():
    return pd.DataFrame([{
        "station_id": "S-1",
        "station_name": "Station 1",
        "latitude": 0.0,
        "longitude": 0.0,
        "distance_to_flood_km": 0.0,
    }])


def test_missing_measurements_remain_insufficient_evidence():
    result = build_priority_table(
        make_station(),
        pd.DataFrame(),
        as_of="2026-12-31",
    )

    assert result.loc[0, "evidence_status"] == "Insufficient evidence"
    assert result.loc[0, "record_count"] == 0
    assert result.loc[0, "parameter_count"] == 0
    assert result.loc[0, "review_priority"] == "Higher review priority"


def test_recent_pre_event_records_reduce_freshness_points():
    measurements = pd.DataFrame([{
        "station_id": "S-1",
        "sample_date": "2026-12-01T00:00:00Z",
        "parameter": "pH",
        "value": 7.0,
        "unit": "pH",
        "source_file": "test.csv",
    }])

    result = build_priority_table(
        make_station(),
        measurements,
        as_of="2026-12-31",
    )

    assert result.loc[0, "freshness_points"] == 3
    assert result.loc[0, "record_count"] == 1
    assert result.loc[0, "evidence_status"] == "Historical records available"


def test_post_event_records_are_excluded_from_historical_baseline():
    measurements = pd.DataFrame([
        {
            "station_id": "S-1",
            "sample_date": "2026-12-01T00:00:00Z",
            "parameter": "pH",
            "value": 7.0,
            "unit": "pH",
            "source_file": "before.csv",
        },
        {
            "station_id": "S-1",
            "sample_date": "2027-01-10T00:00:00Z",
            "parameter": "Nitrate",
            "value": 2.0,
            "unit": "mg/L",
            "source_file": "after.csv",
        },
    ])

    result = build_priority_table(
        make_station(),
        measurements,
        as_of="2026-12-31",
    )

    assert result.loc[0, "record_count"] == 1
    assert result.loc[0, "parameter_count"] == 1
    assert result.loc[0, "post_event_record_count"] == 1
    assert result.loc[0, "latest_sample"] == pd.Timestamp(
        "2026-12-01T00:00:00Z"
    )


def test_event_date_changes_sample_freshness():
    measurements = pd.DataFrame([{
        "station_id": "S-1",
        "sample_date": "2025-01-01T00:00:00Z",
        "parameter": "pH",
        "value": 7.0,
        "unit": "pH",
        "source_file": "test.csv",
    }])

    early = build_priority_table(
        make_station(),
        measurements,
        as_of="2025-02-01",
    )

    later = build_priority_table(
        make_station(),
        measurements,
        as_of="2027-01-02",
    )

    assert early.loc[0, "freshness_points"] == 3
    assert later.loc[0, "freshness_points"] == 20


def test_missing_records_do_not_create_fake_parameters():
    result = build_priority_table(
        make_station(),
        pd.DataFrame(),
        as_of="2026-12-31",
    )

    assert result.loc[0, "parameter_count"] == 0
    assert result.loc[0, "record_count"] == 0
    assert pd.isna(result.loc[0, "latest_sample"])
