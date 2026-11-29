"""Align AI references, transfer color across the shot, and export with source audio."""
import os
import argparse
import json
from fractions import Fraction
from pathlib import Path
import subprocess
import tempfile

import cv2
import numpy as np

from color_references import ENDPOINT, color_references, generate
from prepare_video import prepare


def align_reference(source, candidate):
    """Align at reference resolution; reject candidates with changed structure."""
    height, width = candidate.shape[:2]
    original = cv2.resize(source, (width, height), interpolation=cv2.INTER_AREA)
    target = cv2.cvtColor(original, cv2.COLOR_BGR2GRAY)
    moving = cv2.cvtColor(candidate, cv2.COLOR_BGR2GRAY)
    matrix = np.eye(2, 3, dtype=np.float32)
    if target.std() < 2:
        return candidate
    try:
        score, matrix = cv2.findTransformECC(
            target, moving, matrix, cv2.MOTION_AFFINE,
            (cv2.TERM_CRITERIA_COUNT | cv2.TERM_CRITERIA_EPS, 40, 1e-5),
        )
    except cv2.error:
        return None
    if (not np.isfinite(score) or score < .7
            or np.max(np.abs(matrix[:, :2] - np.eye(2))) > .12
            or abs(matrix[0, 2]) > width * .1 or abs(matrix[1, 2]) > height * .1):
        return None
    return cv2.warpAffine(candidate, matrix, (width, height),
                          flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP,
                          borderMode=cv2.BORDER_REFLECT_101)


def load_references(root, source_shot, color_shot, color_root, endpoint):
    result = {}
    reserved = {item["frame"] for item in source_shot["references"]}
    for source_ref, color_ref in zip(source_shot["references"], color_shot["references"], strict=True):
        if source_ref["frame"] != color_ref["frame"]:
            raise ValueError("Source and color reference frames disagree")
        source_path = root / source_ref["image"]
        source = cv2.imread(str(source_path))
        candidate = cv2.imread(str(color_root / color_ref["image"]))
        if source is None or candidate is None:
            raise ValueError("Unable to read a reference image")
        corrected = align_reference(source, candidate)
        if corrected is None:
            replacement = generate(source_path.read_bytes(), endpoint)
            candidate = cv2.imdecode(np.frombuffer(replacement, dtype=np.uint8), cv2.IMREAD_COLOR)
            corrected = align_reference(source, candidate)
        reference_frame = source_ref["frame"]
        if corrected is None:
            # Keep the planned reference count using an independently colorized
            # adjacent source frame, without crossing a shot boundary.
            capture = cv2.VideoCapture(str(root / source_shot["restored"]))
            try:
                for offset in (-1, 1, -2, 2):
                    alternate = reference_frame + offset
                    if alternate in reserved or not source_shot["start"] <= alternate < source_shot["end_exclusive"]:
                        continue
                    if not capture.set(cv2.CAP_PROP_POS_FRAMES, alternate - source_shot["start"]):
                        continue
                    ok, frame = capture.read()
                    if not ok:
                        continue
                    ok, png = cv2.imencode(".png", frame)
                    if not ok:
                        continue
                    raw = generate(png.tobytes(), endpoint)
                    image = cv2.imdecode(np.frombuffer(raw, dtype=np.uint8), cv2.IMREAD_COLOR)
                    corrected = align_reference(frame, image) if image is not None else None
                    if corrected is not None:
                        print(f"Replaced unaligned reference {reference_frame} with frame {alternate}", flush=True)
                        source = frame
                        reference_frame = alternate
                        reserved.add(alternate)
                        break
            finally:
                capture.release()
        if corrected is None:
            raise ValueError(f"No aligned replacement within shot for frame {reference_frame}")
        height, width = corrected.shape[:2]
        gray = cv2.cvtColor(cv2.resize(source, (width, height), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY)
        chroma = cv2.cvtColor(corrected, cv2.COLOR_BGR2LAB)[:, :, 1:]
        result[reference_frame] = (gray, chroma)
    return result






def write_frames(process, video, shot, references, dimensions, mask_directory, names, report, endpoint):
    from mask_transfer import render, frame_quality, partition
    from palette_evidence import UniformPaletteEvidence
    from tracked_export import read_masks
    reference_masks = {index: read_masks(mask_directory, index-shot["start"]) for index in references}
    samples = {}
    uniform_evidence = UniformPaletteEvidence()
    for index, (gray, chroma) in references.items():
        labels = partition(reference_masks[index], (dimensions[1], dimensions[0]))
        labels = cv2.resize(labels.astype(np.float32), (gray.shape[1], gray.shape[0]), interpolation=cv2.INTER_NEAREST)
        for oid in np.unique(labels):
            if oid:
                region = cv2.erode((labels == oid).astype(np.uint8), np.ones((3,3), np.uint8)).astype(bool)
                if region.any():
                    sample = np.median(chroma[region], axis=0)
                    name = names.get(int(oid), "").lower()
                    if any(term in name for term in ("face", "hand", "skin")) and sample[1] < 126:
                        continue
                    samples.setdefault(int(oid), []).append(sample)
                    uniform_evidence.observe(int(oid), index, chroma[labels == oid])
    anchors = {oid: np.median(values, axis=0) for oid, values in samples.items()}
    uniform_palettes = uniform_evidence.palettes()
    previous = None
    repairs = 0
    max_repairs = int(os.getenv("MIRAI_MAX_FRAME_REPAIRS", "12"))
    if max_repairs < 0:
        raise ValueError("MIRAI_MAX_FRAME_REPAIRS must be nonnegative")
    cap = cv2.VideoCapture(str(video))
    indices = sorted(references)
    count = 0
    cursor = 0
    try:
        for index in range(shot["start"], shot["end_exclusive"]):
            ok, frame = cap.read()
            if not ok:
                raise ValueError(f"Missing source frame {index}")
            if (frame.shape[1], frame.shape[0]) != dimensions:
                raise ValueError(f"Unexpected frame dimensions at frame {index}")
            while cursor + 1 < len(indices) and index > indices[cursor + 1]:
                cursor += 1
            left = indices[cursor]
            right = indices[min(cursor + 1, len(indices) - 1)]
            if index in references or index <= indices[0] or index >= indices[-1]:
                nearest = index if index in references else indices[0] if index < indices[0] else indices[-1]
                chosen = [(references[nearest], nearest, 1.)]
            else:
                weight = (index - left) / (right - left)
                chosen = [(references[left], left, 1-weight), (references[right], right, weight)]
            objects = read_masks(mask_directory, index-shot["start"])
            audit = {}
            output, painted, labels = render(frame, chosen, objects, reference_masks, anchors.copy(), target_frame=index, audit=audit, uniform_palettes=uniform_palettes)
            check = frame_quality(frame, output, painted, labels, names, previous, anchors, expected_colored=audit.get("expected_colored"))
            initial_reasons = list(check["reasons"])
            attempts = 0
            while not check["passed"] and attempts < 2 and repairs < max_repairs:
                # A newly exposed region needs evidence from this frame, rather
                # than pulling a neighboring object's color across the boundary.
                ok, png = cv2.imencode(".png", frame)
                if not ok:
                    raise ValueError("Unable to encode a repair reference")
                raw = generate(png.tobytes(), endpoint)
                candidate = cv2.imdecode(np.frombuffer(raw, dtype=np.uint8), cv2.IMREAD_COLOR)
                corrected = align_reference(frame, candidate) if candidate is not None else None
                repairs += 1
                attempts += 1
                if corrected is None:
                    continue
                h, w = corrected.shape[:2]
                gray = cv2.cvtColor(cv2.resize(frame, (w,h)), cv2.COLOR_BGR2GRAY)
                repair = (gray, cv2.cvtColor(corrected, cv2.COLOR_BGR2LAB)[:, :, 1:])
                audit = {}
                output, painted, labels = render(frame, [(repair, index, 1.)], objects,
                                                 {index: objects}, anchors.copy(), target_frame=index, audit=audit, uniform_palettes=uniform_palettes)
                check = frame_quality(frame, output, painted, labels, names, previous, anchors, expected_colored=audit.get("expected_colored"))
                if check["passed"]:
                    references[index] = repair
                    reference_masks[index] = objects
                    indices = sorted(references)
                    cursor = max(0, indices.index(index)-1)
            check.update(frame=index, repair_attempts=attempts, initial_reasons=initial_reasons)
            check["local_fill_pixels"] = int(audit.get("local_fill_pixels",0))
            check["uniform_palette_evidence"] = audit.get("uniform_palette_evidence",[])
            report.write(json.dumps(check) + "\n")
            report.flush()
            if not check["passed"]:
                if hasattr(report, "name"):
                    prefix = Path(report.name).parent / f"colored.debug-frame-{index:08d}"
                    cv2.imwrite(str(prefix)+"-source.png",frame)
                    cv2.imwrite(str(prefix)+"-output.png",output)
                    np.savez_compressed(str(prefix)+"-masks.npz",**{str(k):v for k,v in objects.items()})
                    Path(str(prefix)+"-report.json").write_text(json.dumps({**check,"object_labels":names},indent=2)+"\n",encoding="utf-8")
                raise ValueError(f"Frame {index} failed quality checks after {attempts} repair attempts: {check['reasons']}")
            previous = {int(oid): np.asarray(value) for oid, value in check["objects"].items()}
            process.stdin.write(output.tobytes())
            count += 1
        if cap.read()[0]:
            raise ValueError("Restored shot contains extra frames")
    finally:
        cap.release()
    return count


def video_metadata(source):
    return json.loads(subprocess.check_output([
        "ffprobe", "-v", "error", "-select_streams", "V:0",
        "-show_entries", "stream=width,height,r_frame_rate,avg_frame_rate",
        "-of", "json", str(source),
    ]))["streams"][0]


def normalize_variable_rate(source, root, metadata):
    nominal = metadata["r_frame_rate"]
    average = metadata["avg_frame_rate"]
    if nominal == average and nominal != "0/0":
        return source, nominal
    # Preserve a typical source cadence, limiting inferred rates from VFR timestamps.
    rate = Fraction(nominal) if nominal != "0/0" else Fraction(0)
    if not 1 <= rate <= 120:
        rate = Fraction(average) if average != "0/0" else Fraction(0)
    if not 1 <= rate <= 120:
        rate = Fraction(30)
    fps = f"{rate.numerator}/{rate.denominator}"
    normalized = root / "constant-rate.mkv"
    subprocess.run([
        "ffmpeg", "-nostdin", "-v", "error", "-xerror", "-i", str(source),
        "-map", "0:V:0", "-map", "0:a?", "-vf", f"fps={fps}:start_time=0",
        "-c:v", "ffv1", "-c:a", "aac", str(normalized),
    ], check=True)
    return normalized, fps


def export(source, output, endpoint, reference_cache=None):
    if output.exists():
        raise FileExistsError(output)
    metadata = video_metadata(source)
    width, height = metadata["width"], metadata["height"]
    with tempfile.TemporaryDirectory(dir=output.parent) as work:
        root = Path(work)
        source, fps = normalize_variable_rate(source, root, metadata)
        if source == root / "constant-rate.mkv":
            metadata = video_metadata(source)
            width, height = metadata["width"], metadata["height"]
        prepared, colored = root / "prepared", root / "colored"
        reference_mode = os.getenv("MIRAI_REFERENCE_MODE", "standard")
        if reference_mode == "standard":
            minimum, max_gap = 4, max(1, round(Fraction(fps)))
        elif reference_mode == "high":
            minimum, max_gap = 36, 12
        else:
            raise ValueError("MIRAI_REFERENCE_MODE must be standard or high")
        prepare(source, prepared, .4, minimum=minimum, max_gap=max_gap)
        manifest_path = prepared / "manifest.json"
        color_manifest = color_references(manifest_path, colored, endpoint, reference_cache)
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        candidate = root / "candidate.mp4"
        command = [
            "ffmpeg", "-nostdin", "-v", "error", "-xerror",
            "-f", "rawvideo", "-pixel_format", "bgr24", "-video_size", f"{width}x{height}",
            "-framerate", fps, "-i", "pipe:0", "-i", str(source),
            "-map", "0:v:0", "-map", "1:a?", "-c:v", "libx264",
            "-vf", "pad=ceil(iw/2)*2:ceil(ih/2)*2", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-movflags", "+faststart", str(candidate),
        ]
        models = None
        if os.getenv("MIRAI_TRACKING", "sam2") != "sam2":
            raise RuntimeError("Mask-based export requires MIRAI_TRACKING=sam2")
        from gpu_tracking import load_models
        from tracked_export import cache_masks
        models = load_models()
        report_path = output.with_suffix(".quality.jsonl")
        report_path.parent.mkdir(parents=True, exist_ok=True)
        with subprocess.Popen(command, stdin=subprocess.PIPE) as encoder:
            try:
                written = 0
                with report_path.open("w", encoding="utf-8") as report:
                    for shot_number, (shot, color_shot) in enumerate(zip(manifest["shots"], color_manifest["shots"], strict=True)):
                        references = load_references(prepared, shot, color_shot, colored, endpoint)
                        if len(references) < shot["required_reference_count"]:
                            raise ValueError("Insufficient distinct aligned shot references")
                        mask_directory = root / f"masks-{shot_number:04d}"
                        names = cache_masks(prepared, shot, models, mask_directory)
                        if not names:
                            raise ValueError("No objects detected in shot; semantic tracking cannot be verified")
                        written += write_frames(
                            encoder, prepared / shot["restored"], shot, references, (width, height),
                            mask_directory, names, report, endpoint,
                        )
                encoder.stdin.close()
                if encoder.wait():
                    raise RuntimeError("MP4 encoding failed")
            except BaseException:
                encoder.kill()
                raise
        if written != manifest["frames"]:
            raise ValueError("Written frame count does not match source")
        subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-xerror", "-i", str(candidate),
                        "-map", "0:v:0", "-map", "0:a?", "-f", "null", "-"], check=True)
        summary = {"pipeline": "mask-transfer-v2", "frames_checked": written,
                   "reference_mode": reference_mode,
                   "source_revision": os.getenv("MIRAI_CODE_REVISION", "unrecorded"),
                   "source_archive_sha256": os.getenv("MIRAI_CODE_SHA256", "unrecorded"),
                   "inspection_stage": "preencode", "encoded_video_decode_verified": True,
                   "automatic_checks_passed": True, "manual_review_required": True,
                   "semantic_color_accuracy_verified": False,
                   "shots": [{"start": s["start"], "end_exclusive": s["end_exclusive"],
                              "reference_count": len(c["references"])}
                             for s,c in zip(manifest["shots"], color_manifest["shots"], strict=True)]}
        output.with_suffix(".quality.json").write_text(json.dumps(summary, indent=2)+"\n", encoding="utf-8")
        candidate.rename(output)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("source", type=Path)
    cli.add_argument("output", type=Path)
    cli.add_argument("--image-endpoint", default=ENDPOINT)
    args = cli.parse_args()
    export(args.source, args.output, args.image_endpoint)
