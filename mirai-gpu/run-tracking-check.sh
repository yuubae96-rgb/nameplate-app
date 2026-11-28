#!/bin/sh
set -eu
: "${MIRAI_INPUT:?Set MIRAI_INPUT to the mounted source video path}"
: "${MIRAI_LABEL:?Set MIRAI_LABEL to a target visible at the start of a shot}"
work_dir=$(mktemp -d)
trap 'rm -rf "$work_dir"' EXIT
python /app/mirai/prepare_video.py "$MIRAI_INPUT" "$work_dir/prepared"
python /app/mirai/gpu_tracking.py "$work_dir/prepared/manifest.json" --label "$MIRAI_LABEL"
