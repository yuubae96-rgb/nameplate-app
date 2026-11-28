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
gcloud run jobs describe mirai-web-export --project="$PROJECT" --region="$REGION" --format=json > "$release_dir/production.json"
gcloud run jobs describe mirai-mask-v2-check --project="$PROJECT" --region="$REGION" --format=json > "$release_dir/staging.json"
python3 - "$release_dir" "$WORKER_IMAGE" <<'PY'
import json,pathlib,sys
p=pathlib.Path(sys.argv[1]); production=json.loads((p/'production.json').read_text()); staging=json.loads((p/'staging.json').read_text())
task=staging['spec']['template']['spec']['template']['spec']
old=production['spec']['template']['spec']['template']['spec']
if task['containers'][0].get('resources',{}).get('limits',{}).get('nvidia.com/gpu')!='1':
    raise SystemExit('Staging has no verified GPU allocation')
if task.get('nodeSelector',{}).get('run.googleapis.com/accelerator')!='nvidia-l4':
    raise SystemExit('Unexpected staging accelerator')
if 'serviceAccountName' in old: task['serviceAccountName']=old['serviceAccountName']
container=task['containers'][0]
if container['image']!=sys.argv[2]:
    raise SystemExit('The requested image differs from the staging job image')
worker_args=['-c','import torch; assert torch.cuda.is_available(), "GPU allocation is required before image generation"; import runpy; runpy.run_path("/app/mirai/cloud_worker.py", run_name="__main__")']
if container.get('command')!=['python'] or container.get('args')!=worker_args:
    raise SystemExit('Staging must verify the baked worker, not a development source bootstrap')
source_metadata=[e for e in container.get('env',[]) if e['name'] in {'MIRAI_CODE_REVISION','MIRAI_CODE_SHA256'}]
container['image']=sys.argv[2]; container['command']=['python']
container['args']=worker_args
# Keep production storage/AI settings and let the gateway supply each job id.
container['env']=[e for e in old['containers'][0].get('env',[]) if e['name'] not in {'MIRAI_JOB_ID','MIRAI_CODE_REVISION','MIRAI_CODE_SHA256'}]
container['env'] += source_metadata
task['timeoutSeconds']='3600'
document={'apiVersion':staging['apiVersion'],'kind':'Job','metadata':{'name':'mirai-web-export'},'spec':staging['spec']}
(p/'promoted-job.json').write_text(json.dumps(document))
PY
gcloud run jobs replace "$release_dir/promoted-job.json" --project="$PROJECT" --region="$REGION"
gcloud run services update-traffic mirai-web --project="$PROJECT" --region="$REGION" --to-revisions="$WEB_REVISION=100"
printf 'Promotion completed; backups: %s\n' "$release_dir"
