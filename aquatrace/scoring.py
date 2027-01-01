
"""Explainable sampling-review priority.

This is a deterministic screening aid, not a contamination,
water-safety, or disease-risk prediction model.
"""
from __future__ import annotations

from datetime import date, datetime

import pandas as pd


def _event_cutoff(value=None) -> pd.Timestamp:
    """Convert the selected event date to an inclusive UTC cutoff."""
    if value is None:
        return pd.Timestamp.now(tz="UTC")

    date_only = isinstance(value, date) and not isinstance(value, datetime)

    if isinstance(value, str):
        date_only = len(value.strip()) == 10

    cutoff = pd.Timestamp(value)

    if cutoff.tzinfo is None:
        cutoff = cutoff.tz_localize("UTC")
    else:
        cutoff = cutoff.tz_convert("UTC")

    if date_only:
        cutoff = cutoff.normalize() + pd.Timedelta(days=1) - pd.Timedelta(nanoseconds=1)

    return cutoff


def build_priority_table(
    stations: pd.DataFrame,
    measurements: pd.DataFrame,
    as_of=None,
) -> pd.DataFrame:
    """
    Build a transparent station review worklist.

    Only records collected on or before the selected event date
    contribute to historical evidence summaries. Later records
    are counted separately and excluded from the baseline.

    Scores are deterministic screening points, not probabilities.
    """
    if stations.empty:
        return pd.DataFrame()

    required_station_columns = {
        "station_id",
        "distance_to_flood_km",
    }
    missing = required_station_columns - set(stations.columns)

    if missing:
        raise ValueError(
            "Station data is missing required columns: "
            + ", ".join(sorted(missing))
        )

    cutoff = _event_cutoff(as_of)
    base = stations.copy()

    base["distance_to_flood_km"] = pd.to_numeric(
        base["distance_to_flood_km"],
        errors="coerce",
    )

    if base["distance_to_flood_km"].isna().any():
        raise ValueError(
            "Some matched stations have invalid flood-distance values."
        )

    if (base["distance_to_flood_km"] < 0).any():
        raise ValueError("Flood distances cannot be negative.")

    if base["station_id"].duplicated().any():
        base = base.drop_duplicates("station_id", keep="first")

    if measurements.empty:
        historical = pd.DataFrame(
            columns=[
                "station_id",
                "latest_sample",
                "record_count",
                "parameter_count",
                "post_event_record_count",
            ]
        )
    else:
        required_measurement_columns = {
            "station_id",
            "sample_date",
            "parameter",
        }
        missing = required_measurement_columns - set(measurements.columns)

        if missing:
            raise ValueError(
                "Measurement data is missing required columns: "
                + ", ".join(sorted(missing))
            )

        m = measurements.copy()
        m["sample_date"] = pd.to_datetime(
            m["sample_date"],
            errors="coerce",
            utc=True,
        )
        m = m.dropna(subset=["station_id", "sample_date"])

        # Do not let samples collected after the flood event
        # influence the historical baseline for that event.
        before_or_on_event = m[m["sample_date"] <= cutoff].copy()
        after_event = m[m["sample_date"] > cutoff].copy()

        if before_or_on_event.empty:
            historical = pd.DataFrame(
                columns=[
                    "station_id",
                    "latest_sample",
                    "record_count",
                    "parameter_count",
                ]
            )
        else:
            historical = before_or_on_event.groupby(
                "station_id",
                dropna=False,
            ).agg(
                latest_sample=("sample_date", "max"),
                record_count=("sample_date", "count"),
                parameter_count=("parameter", "nunique"),
            ).reset_index()

        if after_event.empty:
            post_counts = pd.DataFrame(
                columns=["station_id", "post_event_record_count"]
            )
        else:
            post_counts = after_event.groupby(
                "station_id"
            ).size().rename(
                "post_event_record_count"
            ).reset_index()

        historical = historical.merge(
            post_counts,
            on="station_id",
            how="outer",
        )

    result = base.merge(
        historical,
        on="station_id",
        how="left",
    )

    for column in ["record_count", "parameter_count", "post_event_record_count"]:
        result[column] = result[column].fillna(0).astype(int)

    result["latest_sample"] = pd.to_datetime(
        result["latest_sample"],
        errors="coerce",
        utc=True,
    )

    result["days_since_sample"] = (
        cutoff - result["latest_sample"]
    ).dt.total_seconds() / 86400

    def spatial_points(km):
        if km <= 0.001:
            return 50, "Station intersects the observed flood footprint"

        if km <= 5:
            return 25, "Station is within 5 km of the observed flood footprint"

        return 10, "Station is within the selected review radius"

    def freshness_points(days):
        if pd.isna(days):
            return 20, "No dated historical sample found on or before the event date"

        if days > 730:
            return 20, "Latest pre-event sample is over 2 years old"

        if days > 365:
            return 14, "Latest pre-event sample is over 1 year old"

        if days > 180:
            return 8, "Latest pre-event sample is over 6 months old"

        return 3, "A pre-event sample exists within the last 6 months"

    def coverage_points(count):
        if count == 0:
            return 15, "No distinct historical parameter recorded"

        if count < 3:
            return 10, "Fewer than 3 distinct historical parameters recorded"

        if count < 6:
            return 5, "Fewer than 6 distinct historical parameters recorded"

        return 0, "6 or more distinct historical parameters recorded"

    spatial = result["distance_to_flood_km"].apply(spatial_points)
    freshness = result["days_since_sample"].apply(freshness_points)
    coverage = result["parameter_count"].apply(coverage_points)

    result["spatial_points"] = [item[0] for item in spatial]
    result["freshness_points"] = [item[0] for item in freshness]
    result["coverage_points"] = [item[0] for item in coverage]

    result["priority_score"] = (
        result["spatial_points"]
        + result["freshness_points"]
        + result["coverage_points"]
    )

    result["reasons"] = [
        "; ".join([
            spatial[i][1],
            freshness[i][1],
            coverage[i][1],
        ])
        for i in range(len(result))
    ]

    result["review_priority"] = result["priority_score"].apply(
        lambda score: (
            "Higher review priority"
            if score >= 65
            else (
                "Review recommended"
                if score >= 40
                else "Routine review"
            )
        )
    )

    result["evidence_status"] = result.apply(
        lambda row: (
            "Insufficient evidence"
            if row["record_count"] == 0 or pd.isna(row["latest_sample"])
            else "Historical records available"
        ),
        axis=1,
    )

    result["event_date_used"] = cutoff.strftime("%Y-%m-%d")

    return result.sort_values(
        ["priority_score", "distance_to_flood_km"],
        ascending=[False, True],
    ).reset_index(drop=True)
