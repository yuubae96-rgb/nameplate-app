#!/usr/bin/env bash
# Run in authenticated Cloud Shell. The input object must already exist.
set -euo pipefail
if [[ $# != 2 || "$1" != gs://*/* || -z "$2" || "$2" == *,* || "$1" == *,* ]]; then
    echo 'Usage: bash deploy-tracking-check.sh gs://BUCKET/short-clip.mp4 "target label"' >&2
    exit 2
fi

project=gen-lang-client-0662309151
region=asia-southeast1
job=mirai-tracking-check
model_image="$region-docker.pkg.dev/$project/mirai-color/engine:models-v1"
image="$region-docker.pkg.dev/$project/mirai-color/tracking-check:$(git -C "$(dirname "$0")" rev-parse --short HEAD)"
object_path=${1#gs://}
bucket=${object_path%%/*}
object=${object_path#*/}
label=$2
source_dir=$(cd "$(dirname "$0")" && pwd)
build_dir=$(mktemp -d)
trap 'rm -rf "$build_dir"' EXIT

gcloud storage objects describe "$1" --project="$project" --format='value(name)'
cp "$source_dir"/{Dockerfile,prepare_video.py,track_shot.py,gpu_tracking.py,run-tracking-check.sh} "$build_dir/"
cat > "$build_dir/cloudbuild.yaml" <<CONFIG
steps:
- name: gcr.io/cloud-builders/docker
  args: [build, --build-arg, 'MODEL_IMAGE=$model_image', -t, '$image', .]
images: ['$image']
CONFIG
gcloud builds submit "$build_dir" --project="$project" --region="$region" --config="$build_dir/cloudbuild.yaml"
gcloud beta run jobs deploy "$job" --project="$project" --region="$region" \
    --image="$image" --gpu=1 --gpu-type=nvidia-l4 --no-gpu-zonal-redundancy \
    --cpu=4 --memory=16Gi --max-retries=0 --task-timeout=20m \
    --add-volume="name=input,type=cloud-storage,bucket=$bucket,readonly=true" \
    --add-volume-mount="volume=input,mount-path=/input" \
    --set-env-vars="MIRAI_INPUT=/input/$object,MIRAI_LABEL=$label"
if ! gcloud run jobs execute "$job" --project="$project" --region="$region" --wait; then
    gcloud run jobs logs read "$job" --project="$project" --region="$region" --limit=60 || true
    exit 1
fi
gcloud run jobs logs read "$job" --project="$project" --region="$region" --limit=60
