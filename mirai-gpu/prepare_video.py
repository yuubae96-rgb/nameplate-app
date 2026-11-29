"""Prepare restored shot videos and distinct source frames for AI colorization."""
import argparse
import json
from pathlib import Path
import subprocess
import tempfile

RESTORE = "format=yuv444p,hue=s=0,deflicker=size=5:mode=median,hqdn3d=1.3:1:2:1,eq=contrast=1.02:gamma=1.02,unsharp=5:5:0.15"


def ffmpeg(source, *options):
    return subprocess.run(
        ["ffmpeg", "-nostdin", "-hide_banner", "-v", "error", "-xerror",
         "-i", str(source), "-map", "0:V:0", *options],
        check=True, stdout=subprocess.PIPE, text=True,
    ).stdout


def scan(source, threshold):
    # Metadata's frame index is the selected stream index. Record the input
    # index using scene scores on every decoded frame instead.
    scores = ffmpeg(
        source, "-vf",
        "select='gte(scene,0)',metadata=mode=print:key=lavfi.scene_score:file='pipe\\:1'",
        "-an", "-f", "null", "-",
    )
    cuts = [0]
    count = 0
    for line in scores.splitlines():
        if line.startswith("frame:"):
            count += 1
        elif line.startswith("lavfi.scene_score=") and count > 1:
            if float(line.split("=", 1)[1]) >= threshold:
                cuts.append(count - 1)
    if not count:
        raise ValueError("No decoded video frames")
    return list(zip(cuts, cuts[1:] + [count]))


def reference_indices(start, end, minimum=36, max_gap=12):
    """Return unique source indices from a half-open shot interval."""
    if end <= start or minimum < 1 or max_gap < 1:
        raise ValueError("Empty shot or invalid reference count")
    import math
    count = min(max(minimum, math.ceil((end-start-1)/max_gap)+1), end - start)
    if count == 1:
        return [start]
    return [
        start + round(i * (end - start - 1) / (count - 1))
        for i in range(count)
    ]


def prepare(source, destination, threshold, *, minimum=36, max_gap=12):
    if destination.exists():
        raise FileExistsError(destination)
    shots = scan(source, threshold)
    manifest = {"status": "references_prepared", "frames": shots[-1][1], "restoration_filter": RESTORE, "shots": []}
    # Publish only a complete set. Keep decode/restoration state within each shot.
    with tempfile.TemporaryDirectory(dir=destination.parent) as temporary:
        output = Path(temporary) / "prepared"
        output.mkdir()
        for index, (start, end) in enumerate(shots):
            shot = output / f"shot-{index:04d}"
            shot.mkdir()
            restored = shot / "restored.mkv"
            ffmpeg(
                source, "-vf", f"trim=start_frame={start}:end_frame={end},{RESTORE},setpts=PTS-STARTPTS",
                "-vsync", "0", "-frames:v", str(end - start),
                "-c:v", "ffv1", "-an", str(restored),
            )
            targets = reference_indices(start, end, minimum, max_gap)
            select = "+".join(f"eq(n,{frame - start})" for frame in targets)
            ffmpeg(
                restored, "-vf", f"select='{select}'", "-vsync", "0",
                "-start_number", "0", "-threads", "1", str(shot / "reference-%02d.png"),
            )
            references = [
                {"frame": frame, "image": f"{shot.name}/reference-{i:02d}.png"}
                for i, frame in enumerate(targets)
            ]
            if any(not (output / item["image"]).is_file() for item in references):
                raise ValueError(f"Missing reference frame in shot {index}")
            manifest["shots"].append({
                "start": start, "end_exclusive": end,
                "restored": f"{shot.name}/{restored.name}", "references": references,
                "required_reference_count": min(minimum, end-start),
                "short_shot_all_frames": len(targets) == end-start,
            })
            print(f"Prepared shot {index + 1}/{len(shots)}", flush=True)
        (output / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
        output.rename(destination)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("destination", type=Path)
    parser.add_argument("--scene-threshold", type=float, default=0.4)
    args = parser.parse_args()
    if not 0 < args.scene_threshold <= 1:
        parser.error("--scene-threshold must be greater than 0 and at most 1")
    prepare(args.source, args.destination, args.scene_threshold)
