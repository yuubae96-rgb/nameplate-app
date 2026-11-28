"""Process one uploaded video and publish the output atomically in Cloud Storage."""
import os
from pathlib import Path
import tempfile

from google.api_core.exceptions import NotFound, PreconditionFailed
from google.cloud import storage

from color_references import ENDPOINT
from export_video import export


def run():
    job = os.environ["MIRAI_JOB_ID"]
    if len(job) != 32 or any(c not in "0123456789abcdef" for c in job):
        raise ValueError("Invalid job identifier")
    bucket = storage.Client().bucket(os.environ["MIRAI_BUCKET"])
    prefix = f"web-jobs/{job}"
    failed = bucket.blob(f"{prefix}/failed")

    def reference_cache(name, data=None):
        blob = bucket.blob(f"{prefix}/references/{name}")
        if data is None:
            try:
                return blob.download_as_bytes()
            except NotFound:
                return None
        try:
            blob.upload_from_string(data, content_type="image/png", if_generation_match=0)
        except PreconditionFailed:
            pass

    try:
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "source"
            output = Path(directory) / "colored.mp4"
            bucket.blob(f"{prefix}/source").download_to_filename(str(source))
            export(source, output, os.getenv("MIRAI_IMAGE_ENDPOINT", ENDPOINT), reference_cache)
            bucket.blob(f"{prefix}/colored.mp4").upload_from_filename(
                str(output), content_type="video/mp4", if_generation_match=0,
            )
    except Exception:
        failed.upload_from_string("failed")
        raise


if __name__ == "__main__":
    run()
