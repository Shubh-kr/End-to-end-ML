#!/usr/bin/env bash
# Assemble the GitHub Pages site from a model's files. Both Pages workflows use it, so a release
# and the weekly drift run publish the same pages and neither removes the other's.
#
#   scripts/build_site.sh ARTIFACTS_DIR TAG [DATA_FILE]
#
# ARTIFACTS_DIR holds model.skops, metrics.json, report.html and model_card.md. The site is
# written to ./site: the run report, model card, metrics, API reference and weekly drift page.
set -euo pipefail

artifacts=${1:?artifacts directory}
tag=${2:?release tag}
data=${3:-data/raw/diabetes_130.parquet}

rm -rf site
mkdir -p site
cp "$artifacts/report.html" site/index.html
cp "$artifacts/model_card.md" "$artifacts/metrics.json" site/
uv run readmission-risk api-docs --out site/api --model-version "$tag"
uv run readmission-risk drift --data "$data" --model "$artifacts/model.skops" \
  --metrics "$artifacts/metrics.json" --out site/drift --model-version "$tag"
touch site/.nojekyll
