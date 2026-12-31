# AquaTrace
**Climate-Triggered Water Quality Sampling Intelligence**

AquaTrace is an evidence-first decision-support prototype that helps freshwater monitoring teams review which existing stations may warrant follow-up sampling after an observed flood event.

## Safety boundary
A flood footprint is not proof of contamination. AquaTrace does not diagnose water safety, estimate disease risk, or replace field and laboratory testing. Its output is a sampling-review priority, never a safe/unsafe verdict.

## Current workflow
1. Upload a real observed-flood extent GeoJSON exported from Copernicus Global Flood Monitoring (GFM).
2. Upload the official UNEP GEMS/Water Global Freshwater Quality Archive ZIP.
3. AquaTrace matches actual station coordinates to the flood footprint and a configurable proximity radius.
4. It summarizes historical record dates, parameter coverage, and evidence gaps.
5. It exports an explainable station review worklist.

## Official data sources
- UNEP GEMS/Water Global Freshwater Quality Archive v3: https://doi.org/10.5281/zenodo.18459694
- Copernicus Global Flood Monitoring: https://global-flood.emergency.copernicus.eu/
- GFM STAC documentation: https://stac.eodc.eu/api/v1
- GFM STAC workflow example: https://ocha-dap.github.io/ds-flood-gfm/gfm-exploration/01_querying_gfm.html

The public GEMStat archive is a large CC BY 4.0 ZIP with station metadata and parameter-group CSVs. Its records run through 2024. The prototype currently uses official user-supplied exports rather than claiming a fully automated live connection to every source.

## Run locally
Python 3.11 or later is recommended.

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate
# macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
streamlit run app.py
```

## Method
The numeric score is a deterministic sorting aid only, not a probability or contamination estimate. It combines observed-flood proximity, age of the latest available historical sample, and number of distinct parameters recorded. Missing measurements remain unknown. A station outside the flood polygon may still be affected through hydrological connectivity, which this prototype does not model.

## Limitations
- Satellite flood observations may contain spatial and temporal coverage gaps.
- GEMStat coverage varies by region, station, parameter, and year.
- Historical data does not establish present-day water quality.
- This prototype does not model river networks, flow direction, groundwater, or contamination transport.
- This is not an emergency alerting or regulatory system.

## Attribution
Retain GEMStat source attribution and applicable Copernicus product terms in every report. Code is MIT licensed; source datasets retain their own licenses and provider rights.
