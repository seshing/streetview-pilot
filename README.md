# Street View Pilot

A small-area pipeline for retrieving street-view panoramas, generating perspective views, cropping building images with OpenFACADES, and selecting one representative image per building.

## Setup

Requires Python 3.12, an OpenFACADES checkout, and a working PyTorch installation. The tested server used an NVIDIA GPU. Follow the [OpenFACADES installation instructions](https://github.com/seshing/OpenFACADES) to install PyTorch and the project dependencies in the same environment, then install this project's dependencies:

```bash
python -m pip install -r requirements.txt
```

The tested versions are listed in `requirements.txt`. The complete environment also includes dependencies installed by OpenFACADES and ZenSVI. GPU drivers and suitable PyTorch builds depend on the host.

## Run

Coordinates are latitude and longitude in decimal degrees. Supply the northwestern and southeastern corners of a rectangle. This example uses a small area in Boston:

```bash
python pipeline.py \
  --top-left 42.3153 -71.0855 \
  --bottom-right 42.3148 -71.0845 \
  --openfacades-dir ~/OpenFACADES \
  --output runs/boston-example
```

The output directory must be empty. If omitted, a timestamped directory is created under `runs/`. `--zoom` accepts values from 0 to 5 and defaults to 2. The script queries all H3 resolution 12 cell centres in the rectangle, which can result in many requests.

## Outputs

- `panoramas/` contains downloaded images.
- `metadata/` contains query, panorama, perspective, and run records.
- `perspective/` contains four views per panorama when direction links are available.
- `footprints/buildings.geojson` contains the Overture building footprints used by OpenFACADES.
- `openfacades/02_img/individual_building/` contains building crops from panoramas.
- `representative_buildings/` contains selected images, candidate rankings, and a sample preview.

Each representative image is selected from crops that passed OpenFACADES filtering. The score weights the angle to the nearest footprint edge at 70% and distance from 15 metres at 30%. The nearest edge is only an approximation of the street-facing facade. The score does not directly measure occlusion, sharpness, or completeness.

## Limitations

H3 centre queries are not exhaustive and returned historical images may be incomplete. Panorama IDs are deduplicated and results outside the rectangle are excluded. The four view directions use a Street View neighbour link as a proxy for street direction. They have not been validated against road geometry or calibrated for every panorama source. The script has no automatic resume after interruption. Review image quality and inspect `metadata/queries.csv` for failures.

Confirm that the image source and applicable permissions allow the intended retrieval, storage, processing, and sharing before running a project or distributing data. This repository contains code only and does not grant image rights.
