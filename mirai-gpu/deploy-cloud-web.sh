#!/usr/bin/env bash
# Run from authenticated Cloud Shell after creating the runtime accounts and secret.
set -euo pipefail
: "${MIRAI_GATEWAY_SA:?Cloud Run gateway service account email}"
: "${MIRAI_WORKER_SA:?Cloud Run worker service account email}"
: "${MIRAI_ACCESS_SECRET:?Name of Secret Manager secret for the browser access key}"

project=gen-lang-client-0662309151
region=asia-southeast1
bucket=mirai-color-170018803627
job=mirai-web-export
service=mirai-web
here=$(cd "$(dirname "$0")" && pwd)
version=$(git -C "$here" rev-parse --short HEAD)
image="$region-docker.pkg.dev/$project/mirai-color/web:$version"
build=$(mktemp -d)
trap 'rm -rf "$build"' EXIT
cp "$here"/{cloud_web.py,cloud_worker.py,export_video.py,color_references.py,prepare_video.py} "$build/"
cp "$here/Dockerfile.cloud" "$build/Dockerfile"
gcloud builds submit "$build" --project="$project" --region="$region" --tag="$image"
gcloud run jobs deploy "$job" --project="$project" --region="$region" --image="$image" \
  --service-account="$MIRAI_WORKER_SA" --command=python --args=/app/cloud_worker.py \
  --cpu=4 --memory=8Gi --max-retries=0 --task-timeout=45m --set-env-vars="MIRAI_BUCKET=$bucket"
gcloud run deploy "$service" --project="$project" --region="$region" --image="$image" \
  --service-account="$MIRAI_GATEWAY_SA" --allow-unauthenticated \
  --set-secrets="MIRAI_ACCESS_KEY=$MIRAI_ACCESS_SECRET:latest" \
  --set-env-vars="MIRAI_BUCKET=$bucket,MIRAI_WEB_ORIGIN=https://yuubae96-rgb.github.io,MIRAI_RUN_JOB=projects/$project/locations/$region/jobs/$job"
gcloud run services describe "$service" --region="$region" --project="$project" --format='value(status.url)'
