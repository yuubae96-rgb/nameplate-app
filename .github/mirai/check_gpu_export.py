"""Run the candidate worker on a short clip from the existing test video."""

import json
import os
from pathlib import Path
import runpy
import subprocess
from tempfile import TemporaryDirectory

from google.api_core.exceptions import PreconditionFailed
from google.cloud import storage
import torch

if not torch.cuda.is_available():
    raise RuntimeError("The candidate must run on a CUDA-enabled GPU")
print(f"Mirai GPU: {torch.cuda.get_device_name(0)}", flush=True)

job_id = os.environ["MIRAI_JOB_ID"]
bucket = storage.Client().bucket(os.environ["MIRAI_BUCKET"])
fixture = storage.Client().bucket("mirai-color-170018803627").blob("mirai-test.mp4")
prefix = f"web-jobs/{job_id}"
with TemporaryDirectory() as directory:
    original = Path(directory) / "fixture.mp4"
    clip = Path(directory) / "clip.mp4"
    fixture.download_to_filename(original)
    subprocess.run(
        [
            "ffmpeg", "-v", "error", "-ss", "1", "-i", str(original),
            "-an", "-vf", "fps=24,scale=640:-2,format=gray",
            "-frames:v", "36", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(clip),
        ],
        check=True,
    )
    source = bucket.blob(f"{prefix}/source")
    try:
        source.upload_from_filename(clip, content_type="video/mp4", if_generation_match=0)
    except PreconditionFailed:
        if source.download_as_bytes() != clip.read_bytes():
            raise RuntimeError("Existing GPU test input differs from the generated fixture")
        print(f"Resuming test result {job_id} with its cached references", flush=True)

runpy.run_path("/app/mirai/cloud_worker.py", run_name="__main__")
report = json.loads(bucket.blob(f"{prefix}/colored.quality.json").download_as_bytes())
if (
    report.get("pipeline") != "mask-transfer-v2"
    or report.get("automatic_checks_passed") is not True
    or report.get("frames_checked") != 36
    or not bucket.blob(f"{prefix}/colored.mp4").exists()
):
    raise RuntimeError("The candidate did not pass the real-footage export checks")

print(f"Mirai real-footage GPU export passed for result {job_id}", flush=True)
