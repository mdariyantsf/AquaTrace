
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


# Column names are normalized before matching. For example,
# "GEMS Station Number" becomes "gemsstationnumber".
ALIASES = {
    "station_id": [
        "station_id",
        "stationid",
        "station_code",
        "stationcode",
        "site_id",
        "siteid",
        "gems_station_number",
        "gemsstationnumber",
    ],
    "station_name": [
        "station_name",
        "stationname",
        "site_name",
        "sitename",
        "station_identifier",
        "stationidentifier",
        "name",
    ],
    "latitude": [
        "latitude",
        "lat",
        "station_latitude",
        "y",
    ],
    "longitude": [
        "longitude",
        "lon",
        "long",
        "station_longitude",
        "x",
    ],
    "sample_date": [
        "sample_date",
        "sampling_date",
        "date",
        "datetime",
        "sample_datetime",
        "observation_date",
    ],
    "parameter": [
        "parameter",
        "parameter_name",
        "parametername",
        "parameter_code",
        "parametercode",
        "determinant",
    ],
    "value": [
        "value",
        "result",
        "result_value",
        "measurement",
        "measured_value",
    ],
    "unit": [
        "unit",
        "unit_name",
        "unitname",
        "result_unit",
        "unit_of_measure",
    ],
}


def norm(value: object) -> str:
    """Normalize a column name for schema matching."""
    return re.sub(r"[^a-z0-9]+", "", str(value).strip().lower())


def find_column(
    columns: Iterable[object],
    field: str,
    required: bool = True,
) -> str | None:
    """Find a source column using known GEMStat and common aliases."""
    columns = list(columns)
    normalized = {norm(column): str(column) for column in columns}

    if field not in ALIASES:
        raise ValueError(f"Unknown field requested: {field}")

    for candidate in ALIASES[field]:
        key = norm(candidate)
        if key in normalized:
            return normalized[key]

    if required:
        raise ValueError(
            f"Could not identify the '{field}' column. "
            f"Available columns: {', '.join(map(str, columns))}"
        )

    return None


def load_flood_geojson(file_bytes: bytes):
    """Return a valid union of Polygon/MultiPolygon GeoJSON geometries."""
    try:
        obj = json.loads(file_bytes.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(
            "Flood file is not valid UTF-8 GeoJSON."
        ) from exc

    if not isinstance(obj, dict):
        raise ValueError("GeoJSON root must be an object.")

    if obj.get("type") == "FeatureCollection":
        features = obj.get("features", [])
    else:
        features = [obj]

    geometries = []
    properties = []

    for feature in features or []:
        if not isinstance(feature, dict):
            continue

        if feature.get("type") == "Feature":
            geom_obj = feature.get("geometry")
            feature_properties = feature.get("properties") or {}
        else:
            geom_obj = feature
            feature_properties = {}

        if not geom_obj:
            continue

        try:
            geom = shape(geom_obj)
        except Exception:
            continue

        if geom.geom_type not in {"Polygon", "MultiPolygon"}:
            continue

        if not geom.is_valid:
            geom = geom.buffer(0)

        if geom.is_empty:
            continue

        if geom.geom_type not in {"Polygon", "MultiPolygon"}:
            continue

        geometries.append(geom)
        properties.append(feature_properties)

    if not geometries:
        raise ValueError(
            "No valid Polygon or MultiPolygon flood extent was found."
        )

    combined = unary_union(geometries)

    if combined.is_empty:
        raise ValueError("The combined flood geometry is empty.")

    if not combined.is_valid:
        combined = combined.buffer(0)

    if combined.is_empty:
        raise ValueError("Could not create a valid flood geometry.")

    return combined, properties


def _find_member(names: list[str], token: str) -> str | None:
    """Find a CSV member by token in its filename."""
    matches = [
        name
        for name in names
        if name.lower().endswith(".csv")
        and token.lower() in name.rsplit("/", 1)[-1].lower()
    ]
    return matches[0] if matches else None


def _read_csv_header(
    zf: zipfile.ZipFile,
    member: str,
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


def _empty_measurements() -> pd.DataFrame:
    return pd.DataFrame(
        columns=[
            "station_id",
            "sample_date",
            "parameter",
            "value",
            "unit",
            "source_file",
        ]
    )


def load_gemstat_zip(
    file_bytes: bytes,
    flood_geometry,
    radius_km: float = 20.0,
    chunksize: int = 150_000,
    max_measurements: int = 1_000_000,
) -> GemstatResult:
    """
    Load GEMStat stations near an observed flood geometry and scan
    measurement CSVs in chunks.

    Only records belonging to nearby station IDs are retained.
    Source measurements are not fabricated or interpolated.
    """

    if radius_km <= 0:
        raise ValueError("Station review radius must be greater than zero.")

    if chunksize <= 0:
        raise ValueError("CSV chunksize must be greater than zero.")

    if max_measurements <= 0:
        raise ValueError("Maximum measurement count must be greater than zero.")

    if flood_geometry is None or flood_geometry.is_empty:
        raise ValueError("A non-empty flood geometry is required.")

    try:
        archive = zipfile.ZipFile(io.BytesIO(file_bytes))
    except (zipfile.BadZipFile, OSError) as exc:
        raise ValueError(
            "The uploaded file is not a readable ZIP archive."
        ) from exc

    with archive as zf:
        names = zf.namelist()

        station_member = _find_member(names, "station_metadata")

        if station_member is None:
            raise ValueError(
                "Could not find GEMStat_station_metadata.csv "
                "in the ZIP archive."
            )

        try:
            with zf.open(station_member) as handle:
                station_raw = pd.read_csv(handle, low_memory=False)
        except Exception as exc:
            raise ValueError(
                "Could not read the GEMStat station metadata CSV."
            ) from exc

        sid = find_column(station_raw.columns, "station_id")
        lat = find_column(station_raw.columns, "latitude")
        lon = find_column(station_raw.columns, "longitude")
        name_col = find_column(
            station_raw.columns,
            "station_name",
            required=False,
        )

        station_ids = station_raw[sid].astype("string").str.strip()

        station_names = (
            station_raw[name_col].astype("string").str.strip()
            if name_col
            else station_ids.copy()
        )

        stations = pd.DataFrame({
            "station_id": station_ids,
            "station_name": station_names,
            "latitude": pd.to_numeric(
                station_raw[lat], errors="coerce"
            ),
            "longitude": pd.to_numeric(
                station_raw[lon], errors="coerce"
            ),
        })

        stations = stations.dropna(
            subset=["station_id", "latitude", "longitude"]
        )

        stations = stations[
            stations["station_id"].ne("")
            & stations["station_id"].str.lower().ne("nan")
            & stations["latitude"].between(-90, 90)
            & stations["longitude"].between(-180, 180)
        ].copy()

        stations["station_name"] = (
            stations["station_name"]
            .fillna(stations["station_id"])
            .replace("", pd.NA)
            .fillna(stations["station_id"])
        )

        stations = stations.drop_duplicates(
            subset=["station_id"],
            keep="first",
        )

        if stations.empty:
            raise ValueError(
                "No usable station coordinates were found "
                "in the GEMStat metadata."
            )

        # Local azimuthal-equidistant projection for distance screening.
        center = flood_geometry.representative_point()

        local_crs = CRS.from_proj4(
            f"+proj=aeqd +lat_0={center.y} +lon_0={center.x} "
            "+datum=WGS84 +units=m +no_defs"
        )

        project = Transformer.from_crs(
            "EPSG:4326",
            local_crs,
            always_xy=True,
        ).transform

        flood_local = transform_geometry(project, flood_geometry)

        distances = []

        for row in stations.itertuples(index=False):
            point_local = transform_geometry(
                project,
                Point(row.longitude, row.latitude),
            )

            if flood_local.intersects(point_local):
                distance = 0.0
            else:
                distance = flood_local.distance(point_local) / 1000.0

            distances.append(distance)

        stations["distance_to_flood_km"] = distances

        nearby = stations[
            stations["distance_to_flood_km"] <= radius_km
        ].copy()

        if nearby.empty:
            return GemstatResult(
                stations=nearby,
                measurements=_empty_measurements(),
                station_metadata_file=station_member,
                measurement_files_considered=0,
                truncated=False,
            )

        target_ids = set(nearby["station_id"].astype(str))

        # Exclude known metadata CSVs. Remaining CSVs are inspected
        # for the required measurement columns before they are read.
        measurement_members = [
            name
            for name in names
            if name.lower().endswith(".csv")
            and name != station_member
            and "parameter_metadata" not in name.lower()
            and "method_metadata" not in name.lower()
            and "station_metadata" not in name.lower()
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

                # Non-measurement CSVs may exist in an archive.
                # They are not treated as measurement records.
                if not all([c_sid, c_date, c_param, c_value]):
                    continue

                usecols = list(dict.fromkeys(
                    column
                    for column in [
                        c_sid,
                        c_date,
                        c_param,
                        c_value,
                        c_unit,
                    ]
                    if column is not None
                ))

                with zf.open(member) as handle:
                    reader = pd.read_csv(
                        handle,
                        usecols=usecols,
                        chunksize=chunksize,
                        low_memory=False,
                    )

                    for chunk in reader:
                        chunk[c_sid] = (
                            chunk[c_sid]
                            .astype("string")
                            .str.strip()
                        )

                        selected = chunk[
                            chunk[c_sid].isin(target_ids)
                        ]

                        if selected.empty:
                            continue

                        remaining = max_measurements - matched_count

                        if remaining <= 0:
                            truncated = True
                            break

                        # If more matching rows exist than the remaining
                        # capacity, retain only the allowed number.
                        if len(selected) > remaining:
                            selected = selected.iloc[:remaining]
                            truncated = True

                        out = pd.DataFrame({
                            "station_id": (
                                selected[c_sid].astype("string").str.strip()
                            ),
                            "sample_date": pd.to_datetime(
                                selected[c_date],
                                errors="coerce",
                                utc=True,
                            ),
                            "parameter": (
                                selected[c_param].astype("string").str.strip()
                            ),
                            "value": pd.to_numeric(
                                selected[c_value],
                                errors="coerce",
                            ),
                            "unit": (
                                selected[c_unit].astype("string").str.strip()
                                if c_unit
                                else ""
                            ),
                            "source_file": member,
                        })

                        out = out.dropna(
                            subset=["station_id", "sample_date"]
                        )

                        if not out.empty:
                            frames.append(out)
                            matched_count += len(out)

                        if truncated:
                            break

                if truncated:
                    break

            except (
                ValueError,
                KeyError,
                pd.errors.ParserError,
                UnicodeDecodeError,
            ):
                # A CSV that cannot be interpreted as a supported
                # measurement table is not converted into fake data.
                continue

        measurements = (
            pd.concat(frames, ignore_index=True)
            if frames
            else _empty_measurements()
        )

        return GemstatResult(
            stations=nearby,
            measurements=measurements,
            station_metadata_file=station_member,
            measurement_files_considered=len(measurement_members),
            truncated=truncated,
        )
