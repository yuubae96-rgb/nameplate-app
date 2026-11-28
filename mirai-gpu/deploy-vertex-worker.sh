#!/usr/bin/env bash
set -euo pipefail
project=gen-lang-client-0662309151
region=asia-southeast1
job=mirai-web-export
worker="mirai-web-worker@$project.iam.gserviceaccount.com"
here=$(cd "$(dirname "$0")" && pwd)
version=$(git -C "$here" rev-parse --short HEAD)
image="$region-docker.pkg.dev/$project/mirai-color/web:$version"
build=$(mktemp -d)
trap 'rm -rf "$build"' EXIT

gcloud services enable aiplatform.googleapis.com --project="$project"
gcloud projects add-iam-policy-binding "$project" \
  --member="serviceAccount:$worker" --role=roles/aiplatform.user --condition=None
cp "$here"/{cloud_web.py,cloud_worker.py,export_video.py,color_references.py,prepare_video.py} "$build/"
cp "$here/Dockerfile.cloud" "$build/Dockerfile"
gcloud builds submit "$build" --project="$project" --region="$region" --tag="$image"
endpoint="https://aiplatform.googleapis.com/v1/projects/$project/locations/global/publishers/google/models/gemini-3.1-flash-image:generateContent"
gcloud run jobs update "$job" --project="$project" --region="$region" \
  --image="$image" --update-env-vars="MIRAI_IMAGE_ENDPOINT=$endpoint"
