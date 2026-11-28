#!/usr/bin/env bash
set -euo pipefail
project=gen-lang-client-0662309151
region=asia-southeast1
bucket=mirai-color-170018803627
previous=47d16281966a411a8081b18f2ab682ad
trial=$(python3 -c 'import uuid;print(uuid.uuid4().hex)')
here=$(cd "$(dirname "$0")" && pwd)
build=$(mktemp -d)
trap 'rm -rf "$build"' EXIT
image="$region-docker.pkg.dev/$project/mirai-color/tracked-export:$(git -C "$here" rev-parse --short HEAD)"
cp "$here"/*.py "$build/"
cp "$here/Dockerfile.tracked" "$build/Dockerfile"
gcloud builds submit "$build" --project="$project" --region="$region" --tag="$image"
gcloud storage cp --recursive "gs://$bucket/web-jobs/$previous/references" "gs://$bucket/web-jobs/$trial/"
gcloud storage cp "gs://$bucket/web-jobs/$previous/source" "gs://$bucket/web-jobs/$trial/source"
endpoint="https://aiplatform.googleapis.com/v1/projects/$project/locations/global/publishers/google/models/gemini-3.1-flash-image:generateContent"
gcloud beta run jobs deploy mirai-tracked-export --project="$project" --region="$region" --image="$image" \
  --service-account="mirai-web-worker@$project.iam.gserviceaccount.com" \
  --gpu=1 --gpu-type=nvidia-l4 --no-gpu-zonal-redundancy --cpu=8 --memory=32Gi --task-timeout=60m --max-retries=0 \
  --set-env-vars="MIRAI_BUCKET=$bucket,MIRAI_JOB_ID=$trial,MIRAI_IMAGE_ENDPOINT=$endpoint"
gcloud run jobs execute mirai-tracked-export --project="$project" --region="$region" --wait
gcloud storage ls "gs://$bucket/web-jobs/$trial/colored.mp4"
echo "https://yuubae96-rgb.github.io/nameplate-app/video-colorizer.html?miraiJob=$trial"
