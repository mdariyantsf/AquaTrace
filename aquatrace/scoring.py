"""Explainable sampling-review priority; not a contamination or safety model."""
from __future__ import annotations

import pandas as pd


def build_priority_table(
    stations: pd.DataFrame,
    measurements: pd.DataFrame,
    as_of=None
) -> pd.DataFrame:
    if stations.empty:
        return pd.DataFrame()

    as_of = pd.Timestamp(
        as_of or pd.Timestamp.now(tz="UTC")
    )

    if as_of.tzinfo is None:
        as_of = as_of.tz_localize("UTC")

    if measurements.empty:
        summaries = pd.DataFrame(columns=[
            "station_id",
            "latest_sample",
            "record_count",
            "parameter_count"
        ])
    else:
        m = measurements.copy()

        m["sample_date"] = pd.to_datetime(
            m["sample_date"],
            errors="coerce",
            utc=True
        )

        summaries = m.groupby("station_id").agg(
            latest_sample=("sample_date", "max"),
            record_count=("sample_date", "count"),
            parameter_count=("parameter", "nunique"),
        ).reset_index()

    result = stations.merge(
        summaries,
        on="station_id",
        how="left"
    )

    result["record_count"] = (
        result["record_count"].fillna(0).astype(int)
    )

    result["parameter_count"] = (
        result["parameter_count"].fillna(0).astype(int)
    )

    result["latest_sample"] = pd.to_datetime(
        result["latest_sample"],
        errors="coerce",
        utc=True
    )

    result["days_since_sample"] = (
        as_of - result["latest_sample"]
    ).dt.total_seconds() / 86400

    def spatial_points(km):
        if km <= 0.001:
            return 50, "Inside observed flood footprint"

        if km <= 5:
            return 25, "Within 5 km of observed flood footprint"

        return 10, "Within selected review radius"

    def freshness_points(days):
        if pd.isna(days):
            return 20, "No dated sample record found"

        if days > 730:
            return 20, "Latest available sample is over 2 years old"

        if days > 365:
            return 14, "Latest available sample is over 1 year old"

        if days > 180:
            return 8, "Latest available sample is over 6 months old"

        return 3, "A sample record exists within the last 6 months"

    def coverage_points(count):
        if count == 0:
            return 15, "No parameter records found"

        if count < 3:
            return 10, "Fewer than 3 distinct parameters recorded"

        if count < 6:
            return 5, "Fewer than 6 distinct parameters recorded"

        return 0, "6 or more distinct parameters recorded"

    spatial = result["distance_to_flood_km"].apply(
        spatial_points
    )

    freshness = result["days_since_sample"].apply(
        freshness_points
    )

    coverage = result["parameter_count"].apply(
        coverage_points
    )

    result["spatial_points"] = [
        item[0] for item in spatial
    ]

    result["freshness_points"] = [
        item[0] for item in freshness
    ]

    result["coverage_points"] = [
        item[0] for item in coverage
    ]

    result["priority_score"] = (
        result["spatial_points"]
        + result["freshness_points"]
        + result["coverage_points"]
    )

    result["reasons"] = [
        "; ".join([
            spatial[i][1],
            freshness[i][1],
            coverage[i][1]
        ])
        for i in range(len(result))
    ]

    result["review_priority"] = result[
        "priority_score"
    ].apply(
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
            if (
                row["record_count"] == 0
                or pd.isna(row["latest_sample"])
            )
            else "Historical records available"
        ),
        axis=1,
    )

    return result.sort_values(
        ["priority_score", "distance_to_flood_km"],
        ascending=[False, True]
    ).reset_index(drop=True)
