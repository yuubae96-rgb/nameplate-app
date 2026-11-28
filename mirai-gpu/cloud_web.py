"""Authenticated browser gateway for a single operator's Mirai Cloud Run jobs."""
import hmac
import os
from uuid import uuid4

from flask import Flask, Response, abort, jsonify, request, stream_with_context
from google.auth import default
from google.auth.transport.requests import AuthorizedSession
from google.cloud import storage

app = Flask(__name__)
MAX_BYTES = 256 * 1024 * 1024
ORIGIN = os.environ["MIRAI_WEB_ORIGIN"]
JOB = os.environ["MIRAI_RUN_JOB"]
PIN = os.environ["MIRAI_ACCESS_KEY"]
if len(PIN) < 32:
    raise RuntimeError("MIRAI_ACCESS_KEY must have at least 32 characters")
credentials, _ = default(scopes=["https://www.googleapis.com/auth/cloud-platform"])
bucket = storage.Client(credentials=credentials).bucket(os.environ["MIRAI_BUCKET"])


@app.before_request
def authenticate():
    if request.headers.get("Origin") != ORIGIN:
        abort(403)
    if request.method == "OPTIONS":
        return "", 204
    if not hmac.compare_digest(request.headers.get("Authorization", "").encode(), f"Bearer {PIN}".encode()):
        abort(401)


@app.after_request
def browser_headers(response):
    if request.headers.get("Origin") == ORIGIN:
        response.headers["Access-Control-Allow-Origin"] = ORIGIN
        response.headers["Access-Control-Allow-Headers"] = "Authorization, Content-Type"
        response.headers["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"
        response.headers["Vary"] = "Origin"
    response.headers["Cache-Control"] = "no-store"
    return response


def job_files(job_id):
    if len(job_id) != 32 or any(c not in "0123456789abcdef" for c in job_id):
        abort(404)
    prefix = f"web-jobs/{job_id}"
    return [bucket.blob(f"{prefix}/{name}") for name in ("source", "started", "failed", "colored.mp4")]


@app.post("/jobs")
def create():
    data = request.get_json(silent=True) or {}
    size = data.get("size")
    if type(size) is not int or not 0 < size <= MAX_BYTES:
        abort(413)
    job_id = uuid4().hex
    source, *_ = job_files(job_id)
    upload = source.create_resumable_upload_session(
        content_type="application/octet-stream", size=size, origin=ORIGIN,
        if_generation_match=0,
    )
    return jsonify(jobId=job_id, uploadUrl=upload), 201


@app.post("/jobs/<job_id>/start")
def start(job_id):
    source, dispatch, _, _ = job_files(job_id)
    source.reload()
    if not 0 < source.size <= MAX_BYTES:
        abort(413)
    from google.api_core.exceptions import PreconditionFailed
    try:
        dispatch.upload_from_string("started", if_generation_match=0)
    except PreconditionFailed:
        return jsonify(state="running"), 202
    with AuthorizedSession(credentials) as session:
        result = session.post(f"https://run.googleapis.com/v2/{JOB}:run", timeout=25, json={
            "overrides": {"containerOverrides": [{"env": [{"name": "MIRAI_JOB_ID", "value": job_id}]}]},
        })
    if not result.ok:
        app.logger.error("Cloud Run dispatch HTTP %s", result.status_code)
        dispatch.delete(if_generation_match=dispatch.generation)
        abort(502)
    return jsonify(state="running"), 202


@app.get("/jobs/<job_id>")
def status(job_id):
    source, started, failed, output = job_files(job_id)
    if output.exists():
        report = bucket.blob(f"web-jobs/{job_id}/colored.quality.json")
        return jsonify(state="completed", reviewRequired=True, qualityReportAvailable=report.exists())
    if failed.exists():
        return jsonify(state="failed")
    if started.exists():
        return jsonify(state="running")
    if source.exists():
        return jsonify(state="uploaded")
    abort(404)


@app.get("/jobs/<job_id>/quality")
def quality_report(job_id):
    job_files(job_id)
    report = bucket.blob(f"web-jobs/{job_id}/colored.quality.json")
    if not report.exists():
        return jsonify(state="unavailable", automatic_checks_passed=False, manual_review_required=True), 404
    return Response(report.download_as_bytes(), mimetype="application/json")


@app.get("/jobs/<job_id>/video")
def download(job_id):
    *_, output = job_files(job_id)
    output.reload()

    def chunks():
        with output.open("rb") as stream:
            while data := stream.read(1024 * 1024):
                yield data

    return Response(stream_with_context(chunks()), mimetype="video/mp4", headers={
        "Content-Length": str(output.size), "Content-Disposition": 'attachment; filename="mirai-color.mp4"',
    })
