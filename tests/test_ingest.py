
import io
import json
import zipfile

import pandas as pd
import pytest

from aquatrace.ingest import (
    find_column,
    load_flood_geojson,
    load_gemstat_zip,
)


def make_flood_geojson():
    return {
        "type": "FeatureCollection",
        "features": [{
            "type": "Feature",
            "properties": {"source": "test"},
            "geometry": {
                "type": "Polygon",
                "coordinates": [[
                    [-0.02, -0.02],
                    [0.02, -0.02],
                    [0.02, 0.02],
                    [-0.02, 0.02],
                    [-0.02, -0.02],
                ]],
            },
        }],
    }


def make_gemstat_zip():
    station_metadata = pd.DataFrame([
        {
            "GEMS Station Number": "TEST0001",
            "Station Identifier": "Test River Station",
            "Latitude": 0.0,
            "Longitude": 0.0,
            "Country Name": "Test Country",
        },
        {
            "GEMS Station Number": "TEST0002",
            "Station Identifier": "Distant Station",
            "Latitude": 10.0,
            "Longitude": 10.0,
            "Country Name": "Test Country",
        },
    ])

    fluoride = pd.DataFrame([
        {
            "GEMS Station Number": "TEST0001",
            "Sample Date": "2024-05-12",
            "Sample Time": "10:00",
            "Depth": 0,
            "Parameter Code": "F-Tot",
            "Analysis Method Code": "METHOD-1",
            "Value Flags": "",
            "Value": 0.48,
            "Unit": "mg/l",
            "Data Quality": "",
            "Integrated Value": "",
            "Remark": "",
            "License Information": "",
        },
        {
            "GEMS Station Number": "TEST0002",
            "Sample Date": "2024-05-13",
            "Sample Time": "10:00",
            "Depth": 0,
            "Parameter Code": "F-Tot",
            "Analysis Method Code": "METHOD-1",
            "Value Flags": "",
            "Value": 0.50,
            "Unit": "mg/l",
            "Data Quality": "",
            "Integrated Value": "",
            "Remark": "",
            "License Information": "",
        },
    ])

    metadata_csv = station_metadata.to_csv(index=False)
    fluoride_csv = fluoride.to_csv(index=False)

    buffer = io.BytesIO()

    with zipfile.ZipFile(
        buffer,
        mode="w",
        compression=zipfile.ZIP_DEFLATED,
    ) as archive:
        archive.writestr(
            "GEMStat_station_metadata.csv",
            metadata_csv,
        )
        archive.writestr(
            "Fluoride.csv",
            fluoride_csv,
        )

    return buffer.getvalue()


def test_loads_polygon_geojson():
    geo = make_flood_geojson()

    geom, props = load_flood_geojson(
        json.dumps(geo).encode("utf-8")
    )

    assert geom.area > 0
    assert props[0]["source"] == "test"


def test_column_discovery_for_gemstat_headers():
    headers = [
        "GEMS Station Number",
        "Station Identifier",
        "Latitude",
        "Longitude",
        "Sample Date",
        "Parameter Code",
        "Value",
        "Unit",
    ]

    assert find_column(headers, "station_id") == "GEMS Station Number"
    assert find_column(headers, "station_name") == "Station Identifier"
    assert find_column(headers, "latitude") == "Latitude"
    assert find_column(headers, "longitude") == "Longitude"
    assert find_column(headers, "sample_date") == "Sample Date"
    assert find_column(headers, "parameter") == "Parameter Code"
    assert find_column(headers, "value") == "Value"
    assert find_column(headers, "unit") == "Unit"


def test_reads_gemstat_station_metadata_and_measurements():
    flood_geometry, _ = load_flood_geojson(
        json.dumps(make_flood_geojson()).encode("utf-8")
    )

    archive_bytes = make_gemstat_zip()

    result = load_gemstat_zip(
        archive_bytes,
        flood_geometry,
        radius_km=20,
        chunksize=1,
    )

    assert result.station_metadata_file == "GEMStat_station_metadata.csv"

    assert result.stations["station_id"].tolist() == ["TEST0001"]
    assert result.stations.iloc[0]["station_name"] == "Test River Station"

    assert len(result.measurements) == 1

    measurement = result.measurements.iloc[0]

    assert measurement["station_id"] == "TEST0001"
    assert measurement["parameter"] == "F-Tot"
    assert measurement["value"] == pytest.approx(0.48)
    assert measurement["unit"] == "mg/l"
    assert measurement["sample_date"] == pd.Timestamp(
        "2024-05-12T00:00:00Z"
    )

    assert result.truncated is False
    assert result.measurement_files_considered == 1


def test_invalid_zip_is_rejected():
    flood_geometry, _ = load_flood_geojson(
        json.dumps(make_flood_geojson()).encode("utf-8")
    )

    with pytest.raises(ValueError, match="readable ZIP"):
        load_gemstat_zip(
            b"this is not a zip file",
            flood_geometry,
        )
