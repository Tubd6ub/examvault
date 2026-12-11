#!/usr/bin/env bash
# =============================================================================
# ExamVault Docker Optimization Comparison Script (CSE363)
# Builds both app/Dockerfile.baseline and app/Dockerfile, then prints image
# size, layer count, runtime user, and HEALTHCHECK verification for our report.
# =============================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"

BASELINE_TAG="examvault-api:baseline"
OPTIMIZED_TAG="examvault-api:optimized"

cd "${REPO_ROOT}"

echo "Building baseline image (${BASELINE_TAG}) from app/Dockerfile.baseline..."
docker build -f app/Dockerfile.baseline -t "${BASELINE_TAG}" .

echo ""
echo "Building optimized image (${OPTIMIZED_TAG}) from app/Dockerfile..."
docker build -f app/Dockerfile -t "${OPTIMIZED_TAG}" .

baseline_bytes="$(docker image inspect -f '{{.Size}}' "${BASELINE_TAG}")"
optimized_bytes="$(docker image inspect -f '{{.Size}}' "${OPTIMIZED_TAG}")"

baseline_mb="$(awk "BEGIN {printf \"%.1f\", ${baseline_bytes}/1048576}")"
optimized_mb="$(awk "BEGIN {printf \"%.1f\", ${optimized_bytes}/1048576}")"
reduction_pct="$(awk "BEGIN {printf \"%.1f\", (1 - (${optimized_bytes}/${baseline_bytes})) * 100}")"

baseline_layers="$(docker history -q "${BASELINE_TAG}" | wc -l | tr -d ' ')"
optimized_layers="$(docker history -q "${OPTIMIZED_TAG}" | wc -l | tr -d ' ')"

baseline_user="$(docker run --rm --entrypoint id "${BASELINE_TAG}")"
optimized_user="$(docker run --rm --entrypoint id "${OPTIMIZED_TAG}")"

baseline_hc="$(docker image inspect -f '{{if .Config.Healthcheck}}Configured{{else}}None{{end}}' "${BASELINE_TAG}")"
optimized_hc="$(docker image inspect -f '{{if .Config.Healthcheck}}Configured{{else}}None{{end}}' "${OPTIMIZED_TAG}")"

echo ""
echo "============================================================================"
echo "ExamVault Docker Image Optimization Comparison"
echo "============================================================================"
printf "%-24s | %-28s | %-28s\n" "Metric" "Baseline (Dockerfile.baseline)" "Optimized (Dockerfile)"
printf "%-24s-+-%-28s-+-%-28s\n" "------------------------" "----------------------------" "----------------------------"
printf "%-24s | %-28s | %-28s\n" "Image Size" "${baseline_mb} MB (${baseline_bytes} B)" "${optimized_mb} MB (${optimized_bytes} B)"
printf "%-24s | %-28s | %-28s\n" "History Layers" "${baseline_layers}" "${optimized_layers}"
printf "%-24s | %-28s | %-28s\n" "HEALTHCHECK" "${baseline_hc}" "${optimized_hc}"
echo "----------------------------------------------------------------------------"
echo "Size Reduction : ${reduction_pct}%"
echo "Baseline User  : ${baseline_user}"
echo "Optimized User : ${optimized_user}"
echo "============================================================================"
