"""Align AI references, transfer color across the shot, and export with source audio."""
import os
import argparse
import json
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


def warp_chroma(frame, reference):
    gray, chroma = reference
    height, width = gray.shape
    target = cv2.cvtColor(cv2.resize(frame, (width, height), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY)
    flow = cv2.calcOpticalFlowFarneback(target, gray, None, .5, 4, 21, 3, 5, 1.2, 0)
    y, x = np.mgrid[:height, :width].astype(np.float32)
    x += flow[:, :, 0]
    y += flow[:, :, 1]
    return cv2.remap(chroma, x, y, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)


class StaticBackground:
    """Keep chroma at stable screen locations until motion invalidates it."""

    def __init__(self):
        self.gray = None

    def apply(self, lab, objects):
        gray = cv2.GaussianBlur(lab[:, :, 0], (5, 5), 0)
        chroma = lab[:, :, 1:]
        if self.gray is None:
            self.gray = gray.copy()
            self.color = chroma.copy()
            self.age = np.zeros(gray.shape, dtype=np.uint8)
        changed = cv2.absdiff(self.gray, gray) > 8
        for mask in objects.values():
            changed |= mask
        changed = cv2.dilate(changed.astype(np.uint8), np.ones((7, 7), np.uint8)).astype(bool)
        self.age = cv2.add(self.age, 1)
        self.age[changed] = 0
        refresh = self.age <= 3
        self.gray[refresh] = gray[refresh]
        self.color[refresh] = chroma[refresh]
        chroma[~refresh] = self.color[~refresh]


def write_frames(process, video, shot, references, dimensions, masks=None):
    from temporal_chroma import TemporalChroma

    temporal = TemporalChroma() if masks is not None else None
    anchors = {}
    background = StaticBackground() if masks is not None else None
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
            if index in references:
                chroma = references[index][1]
            elif index < indices[0] or index > indices[-1]:
                nearest = indices[0] if index < indices[0] else indices[-1]
                chroma = warp_chroma(frame, references[nearest])
            else:
                weight = (index - left) / (right - left)
                chroma = cv2.addWeighted(warp_chroma(frame, references[left]), 1 - weight,
                                         warp_chroma(frame, references[right]), weight, 0)
            lab = cv2.cvtColor(frame, cv2.COLOR_BGR2LAB)
            lab[:, :, 1:] = cv2.resize(chroma, (frame.shape[1], frame.shape[0]))
            if masks is not None:
                from tracked_export import stabilize
                frame_index, objects = next(masks)
                if frame_index != index - shot["start"]:
                    raise ValueError("Tracking and render indices differ")
                background.apply(lab, objects)
                stabilize(lab[:, :, 1:], objects, anchors, index in references)
                temporal.apply(frame, lab[:, :, 1:])
            process.stdin.write(cv2.cvtColor(lab, cv2.COLOR_LAB2BGR).tobytes())
            count += 1
        if cap.read()[0]:
            raise ValueError("Restored shot contains extra frames")
    finally:
        cap.release()
    return count


def export(source, output, endpoint, reference_cache=None):
    if output.exists():
        raise FileExistsError(output)
    metadata = json.loads(subprocess.check_output([
        "ffprobe", "-v", "error", "-select_streams", "V:0",
        "-show_entries", "stream=width,height,r_frame_rate,avg_frame_rate",
        "-of", "json", str(source),
    ]))["streams"][0]
    if metadata["r_frame_rate"] != metadata["avg_frame_rate"]:
        raise ValueError("Variable or ambiguous frame rate is unsupported by this exporter")
    width, height = metadata["width"], metadata["height"]
    with tempfile.TemporaryDirectory(dir=output.parent) as work:
        root = Path(work)
        prepared, colored = root / "prepared", root / "colored"
        prepare(source, prepared, .4)
        manifest_path = prepared / "manifest.json"
        color_manifest = color_references(manifest_path, colored, endpoint, reference_cache)
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        candidate = root / "candidate.mp4"
        command = [
            "ffmpeg", "-nostdin", "-v", "error", "-xerror",
            "-f", "rawvideo", "-pixel_format", "bgr24", "-video_size", f"{width}x{height}",
            "-framerate", metadata["r_frame_rate"], "-i", "pipe:0", "-i", str(source),
            "-map", "0:v:0", "-map", "1:a?", "-c:v", "libx264",
            "-vf", "pad=ceil(iw/2)*2:ceil(ih/2)*2", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-movflags", "+faststart", str(candidate),
        ]
        models = None
        if os.getenv("MIRAI_TRACKING") == "sam2":
            from gpu_tracking import load_models
            from tracked_export import shot_masks
            models = load_models()
        with subprocess.Popen(command, stdin=subprocess.PIPE) as encoder:
            try:
                written = 0
                for shot, color_shot in zip(manifest["shots"], color_manifest["shots"], strict=True):
                    references = load_references(prepared, shot, color_shot, colored, endpoint)
                    written += write_frames(
                        encoder, prepared / shot["restored"], shot, references, (width, height),
                        shot_masks(prepared, shot, models) if models else None,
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
        candidate.rename(output)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("source", type=Path)
    cli.add_argument("output", type=Path)
    cli.add_argument("--image-endpoint", default=ENDPOINT)
    args = cli.parse_args()
    export(args.source, args.output, args.image_endpoint)
