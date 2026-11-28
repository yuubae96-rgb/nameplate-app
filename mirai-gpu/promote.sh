#!/usr/bin/env bash
# Promote only after a real-footage staging run has passed its automatic gates.
set -euo pipefail
PROJECT=${MIRAI_PROJECT:-gen-lang-client-0662309151}
REGION=${MIRAI_REGION:-asia-southeast1}
BUCKET=${MIRAI_BUCKET:-mirai-color-170018803627}
STAGING_ID=${1:?Provide the staging job's 32-character result id}
WORKER_IMAGE=${2:?Provide the tested worker image digest or tag}
WEB_REVISION=${3:?Provide the verified gateway revision}
case "$STAGING_ID" in *[!a-f0-9]*|'') echo 'Invalid staging result id' >&2; exit 2;; esac
test "${#STAGING_ID}" -eq 32
release_dir=$(mktemp -d "$HOME/mirai-promotion.XXXXXX")
gcloud storage cp "gs://$BUCKET/web-jobs/$STAGING_ID/colored.quality.json" "$release_dir/quality.json"
python3 - "$release_dir/quality.json" <<'PY'
import json,sys
r=json.load(open(sys.argv[1]))
if r.get('pipeline')!='mask-transfer-v2' or r.get('automatic_checks_passed') is not True or r.get('frames_checked',0)<1:
    raise SystemExit('The staging result did not pass automatic quality gates')
print('Staging automatic checks passed. Manual and semantic review are still required.')
PY
gcloud run jobs describe mirai-web-export --project="$PROJECT" --region="$REGION" --format=export > "$release_dir/worker-before.yaml"
gcloud run services describe mirai-web --project="$PROJECT" --region="$REGION" --format=export > "$release_dir/gateway-before.yaml"
gcloud run jobs update mirai-web-export --project="$PROJECT" --region="$REGION" --image="$WORKER_IMAGE" --command=python --args=/app/mirai/cloud_worker.py
gcloud run services update-traffic mirai-web --project="$PROJECT" --region="$REGION" --to-revisions="$WEB_REVISION=100"
printf 'Promotion completed; backups: %s\n' "$release_dir"
