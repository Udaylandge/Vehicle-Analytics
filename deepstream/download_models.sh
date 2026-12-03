#!/usr/bin/env bash
# Fetch or copy the DeepStream primary detector (TrafficCamNet) and secondary
# car color classifier (Secondary_CarColor) into deepstream/models/.
#
# Model provenance:
# 1. TrafficCamNet (pruned_v1.0) - NVIDIA TAO NGC Registry:
#    https://catalog.ngc.nvidia.com/orgs/nvidia/teams/tao/models/trafficcamnet
# 2. Secondary_CarColor (ResNet-18 Caffe) - Bundled with NVIDIA DeepStream SDK
#    samples at /opt/nvidia/deepstream/deepstream/samples/models/Secondary_CarColor/
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
MODELS_DIR="${MODELS_DIR:-$SCRIPT_DIR/models}"
TCN_DIR="$MODELS_DIR/trafficcamnet"
COLOR_DIR="$MODELS_DIR/secondary_carcolor"
DS_SAMPLE_COLOR="/opt/nvidia/deepstream/deepstream/samples/models/Secondary_CarColor"

mkdir -p "$TCN_DIR" "$COLOR_DIR"

echo "[1/2] Downloading TrafficCamNet (pruned_v1.0) from NVIDIA NGC..."
NGC_BASE="https://api.ngc.nvidia.com/v2/models/nvidia/tao/trafficcamnet/versions/pruned_v1.0/files"
for fname in resnet18_trafficcamnet_pruned.etlt trafficnet_int8.txt; do
  if [ ! -f "$TCN_DIR/$fname" ]; then
    curl -fSL "$NGC_BASE/$fname" -o "$TCN_DIR/$fname"
  else
    echo "  cached: $TCN_DIR/$fname"
  fi
done

echo "[2/2] Preparing Secondary_CarColor model..."
if [ -d "$DS_SAMPLE_COLOR" ]; then
  cp -u "$DS_SAMPLE_COLOR"/resnet18.caffemodel "$COLOR_DIR/"
  cp -u "$DS_SAMPLE_COLOR"/resnet18.prototxt "$COLOR_DIR/"
  cp -u "$DS_SAMPLE_COLOR"/mean.ppm "$COLOR_DIR/"
  echo "  copied from $DS_SAMPLE_COLOR"
else
  echo "Warning: $DS_SAMPLE_COLOR not found on host." >&2
  echo "Inside the DeepStream container, run this script to copy Secondary_CarColor," >&2
  echo "or copy resnet18.caffemodel, resnet18.prototxt, and mean.ppm into $COLOR_DIR." >&2
  exit 1
fi

echo "Models ready under $MODELS_DIR"
