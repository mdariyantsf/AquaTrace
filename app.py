
from __future__ import annotations

from datetime import date

import plotly.express as px
import streamlit as st
from shapely.geometry import mapping

from aquatrace.ingest import load_flood_geojson, load_gemstat_zip
from aquatrace.scoring import build_priority_table


st.set_page_config(
    page_title="AquaTrace",
    page_icon="💧",
    layout="wide",
)

st.markdown("""
<style>
.block-container {
    padding-top: 2rem;
    max-width: 1440px;
}
.hero {
    padding: 1.5rem 1.7rem;
    border-radius: 18px;
    background: linear-gradient(120deg,#092b38,#126b69);
    color: white;
}
.hero h1 {
    margin: 0;
    font-size: 2.25rem;
}
.hero p {
    margin: .4rem 0 0;
    color: #d5eeee;
}
.notice {
    padding: 1rem 1.1rem;
    border-left: 4px solid #d49b2b;
    background: #fff8e8;
    border-radius: 8px;
    color: #4b3b1d;
}
</style>

<div class="hero">
    <h1>💧 AquaTrace</h1>
    <p>Climate-triggered water-quality sampling intelligence</p>
    <p>Evidence-first decision support · Real source records · Explainable review priorities</p>
</div>
""", unsafe_allow_html=True)

st.markdown("""
<div class="notice">
<b>Safety boundary:</b> Flood exposure does not prove contamination.
AquaTrace prioritizes where monitoring teams may review follow-up sampling.
It does not declare water safe or unsafe, diagnose contamination,
or replace field and laboratory testing.
</div>
""", unsafe_allow_html=True)


with st.sidebar:
    st.header("Analysis setup")

    event_name = st.text_input(
        "Flood event name",
        placeholder="Official event label",
    )

    event_date = st.date_input(
        "Observed flood date",
        value=date.today(),
        help="Historical records collected after this date are excluded from the pre-event evidence baseline.",
    )

    radius_km = st.slider(
        "Station review radius (km)",
        min_value=1,
        max_value=100,
        value=20,
    )

    st.caption(
        "This is a screening distance, not a hydrological impact boundary."
    )


left, right = st.columns(2)

with left:
    flood_file = st.file_uploader(
        "Observed flood extent (GeoJSON)",
        type=["geojson", "json"],
    )
    st.caption(
        "Upload a Polygon/MultiPolygon export of observed flood extent from Copernicus GFM."
    )

with right:
    gemstat_file = st.file_uploader(
        "GEMStat GFQA archive (ZIP)",
        type=["zip"],
    )
    st.caption(
        "Upload the official open-data archive from Zenodo."
    )


st.link_button(
    "Open Copernicus GFM",
    "https://global-flood.emergency.copernicus.eu/",
)

st.link_button(
    "Open GEMStat GFQA v3 on Zenodo",
    "https://doi.org/10.5281/zenodo.18459694",
)


if st.button(
    "Run evidence-based station review",
    type="primary",
    disabled=not (flood_file and gemstat_file),
):
    if not event_name.strip():
        st.error("Enter the flood event name before running the analysis.")
        st.stop()

    try:
        with st.spinner("Validating observed flood geometry..."):
            flood_geometry, flood_properties = load_flood_geojson(
                flood_file.getvalue()
            )

        with st.spinner("Reading station metadata and screening station locations..."):
            result = load_gemstat_zip(
                gemstat_file.getvalue(),
                flood_geometry,
                radius_km=radius_km,
            )

        with st.spinner("Building event-date-aware review priorities..."):
            event_cutoff = f"{event_date.isoformat()}T23:59:59Z"

            table = build_priority_table(
                result.stations,
                result.measurements,
                as_of=event_cutoff,
            )

        st.session_state["analysis"] = {
            "table": table,
            "measurements": result.measurements,
            "event_name": event_name.strip(),
            "event_date": event_date.isoformat(),
            "radius_km": radius_km,
            "flood_name": flood_file.name,
            "gemstat_name": gemstat_file.name,
            "flood_geometry": mapping(flood_geometry),
            "flood_properties": flood_properties,
            "truncated": result.truncated,
            "scanned_files": result.measurement_files_considered,
            "station_metadata_file": result.station_metadata_file,
        }

    except Exception as exc:
        st.error(f"Analysis stopped: {exc}")
        st.info(
            "No synthetic station or measurement data was substituted. "
            "Check the official source files and schema."
        )
        st.stop()


analysis = st.session_state.get("analysis")

if analysis:
    table = analysis["table"]

    st.divider()
    st.header("Station review results")

    st.caption(
        f"Event: {analysis['event_name']} · "
        f"Observed flood date: {analysis['event_date']} · "
        f"Review radius: {analysis['radius_km']} km"
    )

    if analysis["truncated"]:
        st.warning(
            "The measurement scan reached its configured limit. "
            "Results may be incomplete; do not treat this ranking "
            "as a complete archive review."
        )

    if table.empty:
        st.warning(
            "No GEMStat stations were found within the selected radius. "
            "This is a data-coverage result, not evidence that the area is safe."
        )

    else:
        c1, c2, c3, c4 = st.columns(4)

        c1.metric(
            "Stations reviewed",
            f"{len(table):,}",
        )

        c2.metric(
            "Higher review priority",
            f"{(table['review_priority'] == 'Higher review priority').sum():,}",
        )

        c3.metric(
            "Insufficient evidence",
            f"{(table['evidence_status'] == 'Insufficient evidence').sum():,}",
        )

        c4.metric(
            "Pre-event historical records",
            f"{int(table['record_count'].sum()):,}",
        )

        post_event_total = int(
            table["post_event_record_count"].sum()
        )

        st.caption(
            f"Records collected after the selected event date, excluded "
            f"from the historical baseline: {post_event_total:,}"
        )

        st.subheader("Station map")

        color_map = {
            "Higher review priority": "#c2410c",
            "Review recommended": "#d6a21d",
            "Routine review": "#16836b",
        }

        fig = px.scatter_map(
            table,
            lat="latitude",
            lon="longitude",
            color="review_priority",
            color_discrete_map=color_map,
            hover_name="station_name",
            hover_data=[
                "station_id",
                "distance_to_flood_km",
                "latest_sample",
                "record_count",
                "parameter_count",
                "priority_score",
            ],
            zoom=4,
            height=520,
            map_style="open-street-map",
        )

        st.plotly_chart(
            fig,
            use_container_width=True,
        )

        st.subheader("Explainable station worklist")

        cols = [
            "station_id",
            "station_name",
            "latitude",
            "longitude",
            "distance_to_flood_km",
            "latest_sample",
            "days_since_sample",
            "record_count",
            "post_event_record_count",
            "parameter_count",
            "spatial_points",
            "freshness_points",
            "coverage_points",
            "priority_score",
            "review_priority",
            "evidence_status",
            "reasons",
        ]

        view = table[cols].copy()

        view["distance_to_flood_km"] = (
            view["distance_to_flood_km"].round(2)
        )

        view["days_since_sample"] = (
            view["days_since_sample"].round(1)
        )

        st.dataframe(
            view,
            use_container_width=True,
            hide_index=True,
        )

        st.download_button(
            "Download station review CSV",
            data=view.to_csv(index=False).encode("utf-8"),
            file_name="aquatrace_sampling_review.csv",
            mime="text/csv",
        )

        with st.expander("Scoring methodology and interpretation"):
            st.markdown("""
**The score is a deterministic screening aid, not a probability.**

| Component | Maximum points | Interpretation |
|---|---:|---|
| Spatial proximity | 50 | Relationship to the observed flood footprint |
| Historical freshness | 20 | Age of the latest sample on or before the event date |
| Parameter coverage | 15 | Number of distinct historical parameters recorded |

**Important interpretation rules**

- Historical records collected after the selected event date are excluded from the pre-event baseline.
- Stations intersecting the observed flood footprint receive the highest spatial points.
- Older or absent pre-event records increase review urgency because evidence may be stale or missing.
- Fewer distinct historical parameters indicate a possible evidence gap.
- The point thresholds are screening rules, not empirically calibrated risk thresholds.
- Parameter count does not establish whether the measured parameters are sufficient for a particular contaminant or health concern.
- “Routine review” does not mean safe.
- “Higher review priority” does not mean contaminated.
- Field sampling and laboratory testing are required to establish current water quality.
""")

    st.subheader("Source provenance")

    st.write(
        f"- Flood geometry file: `{analysis['flood_name']}`"
    )
    st.write(
        f"- Water-quality archive: `{analysis['gemstat_name']}`"
    )
    st.write(
        f"- Station metadata member: `{analysis['station_metadata_file']}`"
    )
    st.write(
        f"- Measurement CSV files considered: {analysis['scanned_files']}"
    )
    st.write(
        "- Expected flood source: Copernicus Global Flood Monitoring observed flood extent."
    )
    st.write(
        "- Expected water-quality source: UNEP GEMS/Water GFQA open archive."
    )
    st.write(
        "- The open GFQA v3 archive includes records through 2024."
    )

    st.caption(
        "Keep original GEMStat attribution and applicable Copernicus product terms with exported reports."
    )


st.divider()

st.header("What AquaTrace does not claim")

st.markdown("""
- It does not identify contaminated drinking water.
- It does not estimate illness, exposure, or mortality.
- It does not infer that an unobserved area was not flooded.
- It does not treat missing measurements as safe or unsafe.
- It does not model river networks, flow direction, groundwater,
  or contaminant transport.
- It does not replace qualified water-quality professionals
  or laboratory confirmation.
""")

st.caption(
    "AquaTrace · Research prototype · Not for emergency response or regulatory decisions."
)
