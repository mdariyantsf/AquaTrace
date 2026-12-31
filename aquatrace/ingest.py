"""Chunked ingestion for the open GEMStat archive and observed flood GeoJSON."""
from __future__ import annotations

import io
import json
import re
import zipfile
from dataclasses import dataclass
from typing import Iterable

import pandas as pd
from pyproj import CRS, Transformer
from shapely.geometry import Point, shape
from shapely.ops import transform as transform_geometry, unary_union


ALIASES = {
    "station_id": [
        "station_id", "stationid", "station_code",
        "stationcode", "site_id", "siteid"
    ],
    "station_name": [
        "station_name", "stationname", "site_name",
        "sitename", "name"
    ],
    "latitude": ["latitude", "lat", "station_latitude", "y"],
    "longitude": [
        "longitude", "lon", "long", "station_longitude", "x"
    ],
    "sample_date": [
        "sample_date", "sampling_date", "date", "datetime",
        "sample_datetime", "observation_date"
    ],
    "parameter": [
        "parameter", "parameter_name", "parametername",
        "parameter_code", "parametercode", "determinant"
    ],
    "value": [
        "value", "result", "result_value",
        "measurement", "measured_value"
    ],
    "unit": [
        "unit", "unit_name", "unitname",
        "result_unit", "unit_of_measure"
    ],
}


def norm(value: object) -> str:
    return re.sub(r"[^a-z0-9]+", "", str(value).strip().lower())


def find_column(
    columns: Iterable[object],
    field: str,
    required: bool = True
) -> str | None:
    columns = list(columns)
    normalized = {norm(c): str(c) for c in columns}

    for candidate in ALIASES[field]:
        if norm(candidate) in normalized:
            return normalized[norm(candidate)]

    if required:
        raise ValueError(
            f"Could not identify the '{field}' column. Available columns: "
            + ", ".join(map(str, columns))
        )

    return None


def load_flood_geojson(file_bytes: bytes):
    """Return valid union geometry and feature properties from GeoJSON."""
    try:
        obj = json.loads(file_bytes.decode("utf-8-sig"))
    except Exception as exc:
        raise ValueError(
            "Flood file is not valid UTF-8 GeoJSON."
        ) from exc

    features = (
        obj.get("features")
        if obj.get("type") == "FeatureCollection"
        else [obj]
    )

    geometries = []
    properties = []

    for feature in features or []:
        geom_obj = (
            feature.get("geometry")
            if feature.get("type") == "Feature"
            else feature
        )

        if not geom_obj:
            continue

        geom = shape(geom_obj)

        if geom.geom_type not in {"Polygon", "MultiPolygon"}:
            continue

        if not geom.is_valid:
            geom = geom.buffer(0)

        if not geom.is_empty:
            geometries.append(geom)
            properties.append(
                feature.get("properties", {})
                if feature.get("type") == "Feature"
                else {}
            )

    if not geometries:
        raise ValueError(
            "No valid Polygon or MultiPolygon flood extent was found."
        )

    return unary_union(geometries), properties


def _find_member(names: list[str], token: str) -> str | None:
    matches = [
        name for name in names
        if name.lower().endswith(".csv") and token in name.lower()
    ]
    return matches[0] if matches else None


def _read_csv_header(
    zf: zipfile.ZipFile,
    member: str
) -> list[str]:
    with zf.open(member) as handle:
        return list(pd.read_csv(handle, nrows=0).columns)


@dataclass
class GemstatResult:
    stations: pd.DataFrame
    measurements: pd.DataFrame
    station_metadata_file: str
    measurement_files_considered: int
    truncated: bool


def load_gemstat_zip(
    file_bytes: bytes,
    flood_geometry,
    radius_km: float = 20.0,
    chunksize: int = 150_000,
    max_measurements: int = 1_000_000,
) -> GemstatResult:
    """Load stations near the flood extent, then scan measurement CSVs.

    The archive is not loaded wholesale. Only measurement rows for nearby
    station IDs are retained. Unknown schemas fail explicitly or are skipped;
    no synthetic observations are created.
    """
    try:
        zf = zipfile.ZipFile(io.BytesIO(file_bytes))
    except zipfile.BadZipFile as exc:
        raise ValueError(
            "The uploaded file is not a readable ZIP archive."
        ) from exc

    names = zf.namelist()

    station_member = _find_member(names, "station_metadata")

    if station_member is None:
        raise ValueError(
            "Could not find GEMStat_station_metadata.csv in the ZIP archive."
        )

    with zf.open(station_member) as handle:
        station_raw = pd.read_csv(handle, low_memory=False)

    sid = find_column(station_raw.columns, "station_id")
    lat = find_column(station_raw.columns, "latitude")
    lon = find_column(station_raw.columns, "longitude")
    name_col = find_column(
        station_raw.columns,
        "station_name",
        required=False
    )

    stations = pd.DataFrame({
        "station_id": station_raw[sid].astype(str).str.strip(),
        "station_name": (
            station_raw[name_col].astype(str)
            if name_col
            else station_raw[sid].astype(str)
        ),
        "latitude": pd.to_numeric(
            station_raw[lat], errors="coerce"
        ),
        "longitude": pd.to_numeric(
            station_raw[lon], errors="coerce"
        ),
    }).dropna(subset=["latitude", "longitude"])

    stations = stations[
        stations["latitude"].between(-90, 90)
        & stations["longitude"].between(-180, 180)
    ].drop_duplicates("station_id")

    center = flood_geometry.representative_point()

    local_crs = CRS.from_proj4(
        f"+proj=aeqd +lat_0={center.y} +lon_0={center.x} "
        "+datum=WGS84 +units=m +no_defs"
    )

    project = Transformer.from_crs(
        "EPSG:4326",
        local_crs,
        always_xy=True
    ).transform

    flood_local = transform_geometry(project, flood_geometry)

    stations = stations.copy()
    distances = []

    for row in stations.itertuples():
        point_local = transform_geometry(
            project,
            Point(row.longitude, row.latitude)
        )

        distance = (
            0.0
            if flood_local.intersects(point_local)
            else flood_local.distance(point_local) / 1000.0
        )

        distances.append(distance)

    stations["distance_to_flood_km"] = distances

    nearby = stations[
        stations["distance_to_flood_km"] <= radius_km
    ].copy()

    if nearby.empty:
        return GemstatResult(
            nearby,
            pd.DataFrame(),
            station_member,
            0,
            False
        )

    target_ids = set(nearby["station_id"])

    measurement_members = [
        name for name in names
        if name.lower().endswith(".csv")
        and name != station_member
        and "parameter_metadata" not in name.lower()
        and "method_metadata" not in name.lower()
    ]

    frames = []
    matched_count = 0
    truncated = False

    for member in measurement_members:
        try:
            headers = _read_csv_header(zf, member)

            c_sid = find_column(
                headers, "station_id", required=False
            )
            c_date = find_column(
                headers, "sample_date", required=False
            )
            c_param = find_column(
                headers, "parameter", required=False
            )
            c_value = find_column(
                headers, "value", required=False
            )
            c_unit = find_column(
                headers, "unit", required=False
            )

            if not all([c_sid, c_date, c_param, c_value]):
                continue

            usecols = list(dict.fromkeys(
                column
                for column in [
                    c_sid, c_date, c_param, c_value, c_unit
                ]
                if column
            ))

            with zf.open(member) as handle:
                for chunk in pd.read_csv(
                    handle,
                    usecols=usecols,
                    chunksize=chunksize,
                    low_memory=False
                ):
                    chunk[c_sid] = (
                        chunk[c_sid].astype(str).str.strip()
                    )

                    selected = chunk[
                        chunk[c_sid].isin(target_ids)
                    ]

                    if selected.empty:
                        continue

                    remaining = max_measurements - matched_count

                    if len(selected) > remaining:
                        selected = selected.iloc[:remaining]
                        truncated = True

                    out = pd.DataFrame({
                        "station_id": selected[c_sid].astype(str),
                        "sample_date": pd.to_datetime(
                            selected[c_date],
                            errors="coerce",
                            utc=True
                        ),
                        "parameter": selected[c_param].astype(str),
                        "value": pd.to_numeric(
                            selected[c_value],
                            errors="coerce"
                        ),
                        "unit": (
                            selected[c_unit].astype(str)
                            if c_unit
                            else ""
                        ),
                        "source_file": member,
                    }).dropna(subset=["sample_date"])

                    frames.append(out)
                    matched_count += len(out)

                    if matched_count >= max_measurements:
                        truncated = True
                        break

            if truncated:
                break

        except (
            ValueError,
            KeyError,
            pd.errors.ParserError,
            UnicodeDecodeError
        ):
            continue

    measurements = (
        pd.concat(frames, ignore_index=True)
        if frames
        else pd.DataFrame(columns=[
            "station_id",
            "sample_date",
            "parameter",
            "value",
            "unit",
            "source_file"
        ])
    )

    return GemstatResult(
        nearby,
        measurements,
        station_member,
        len(measurement_members),
        truncated
    )
