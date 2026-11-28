"""Run Grounding DINO and SAM 2.1 on the first prepared reference in each shot."""
import argparse
import inspect
import json
from pathlib import Path

from track_shot import track_shot

DINO_MODEL = "IDEA-Research/grounding-dino-tiny"
SAM_CONFIG = "configs/sam2.1/sam2.1_hiera_b+.yaml"
SAM_CHECKPOINT = "/opt/models/sam2.1_hiera_base_plus.pt"


def box_iou(a, b):
    width = max(0, min(a[2], b[2]) - max(a[0], b[0]))
    height = max(0, min(a[3], b[3]) - max(a[1], b[1]))
    intersection = width * height
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - intersection
    return intersection / union if union > 0 else 0.0


def suppress_duplicate_boxes(detections, threshold=0.65):
    kept = []
    for candidate in sorted(detections, key=lambda item: item["score"], reverse=True):
        if any(candidate["label"] == item["label"] and box_iou(candidate["box"], item["box"]) >= threshold for item in kept):
            continue
        kept.append(candidate)
    return kept


def detect(processor, model, image, labels, threshold=0.35):
    text = ". ".join(label.strip().lower().rstrip(".") for label in labels) + "."
    inputs = processor(images=image, text=text, return_tensors="pt").to("cuda")
    outputs = model(**inputs)
    postprocess = processor.post_process_grounded_object_detection
    # Transformers releases have used both threshold and box_threshold.
    threshold_name = "box_threshold" if "box_threshold" in inspect.signature(postprocess).parameters else "threshold"
    result = postprocess(
        outputs, inputs.input_ids, target_sizes=[(image.height, image.width)],
        text_threshold=0.25, **{threshold_name: threshold},
    )[0]
    names = result.get("text_labels", result.get("labels"))
    boxes = []
    for name, score, (x0, y0, x1, y1) in zip(
        names, result["scores"].cpu().tolist(), result["boxes"].cpu().tolist(), strict=True,
    ):
        box = [max(0, x0), max(0, y0), min(image.width, x1), min(image.height, y1)]
        if box[0] < box[2] and box[1] < box[3]:
            boxes.append({"label": str(name), "score": score, "box": box})
    return suppress_duplicate_boxes(boxes)


def load_models():
    import numpy as np
    from PIL import Image
    from sam2.build_sam import build_sam2_video_predictor
    import torch
    from transformers import AutoConfig, AutoModelForZeroShotObjectDetection, AutoProcessor

    if not torch.cuda.is_available():
        raise RuntimeError("CUDA is unavailable")
    processor = AutoProcessor.from_pretrained(DINO_MODEL, local_files_only=True)
    config = AutoConfig.from_pretrained(DINO_MODEL, local_files_only=True)
    config.disable_custom_kernels = True
    dino = AutoModelForZeroShotObjectDetection.from_pretrained(
        DINO_MODEL, config=config, local_files_only=True,
    ).to("cuda").eval()
    predictor = build_sam2_video_predictor(SAM_CONFIG, SAM_CHECKPOINT, device="cuda")
    return processor, dino, predictor


def run(manifest_path, labels):
    import numpy as np
    from PIL import Image
    import torch

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    processor, dino, predictor = load_models()
    report = []
    with torch.inference_mode():
        for shot in manifest["shots"]:
            reference = shot["references"][0]
            start = shot["start"]
            expected_frames = shot["end_exclusive"] - start
            if reference["frame"] != start:
                raise ValueError("The first reference must be the first shot frame")
            with Image.open(manifest_path.parent / reference["image"]) as image:
                detections = detect(processor, dino, image.convert("RGB"), labels)
            prompts = [
                (0, object_id, np.asarray(item["box"], dtype=np.float32))
                for object_id, item in enumerate(detections, 1)
            ]
            mask_counts = {object_id: 0 for _, object_id, _ in prompts}
            frames = 0
            if prompts:
                for _, masks in track_shot(
                    predictor, manifest_path.parent / shot["restored"], expected_frames, prompts,
                ):
                    for object_id, mask in masks.items():
                        mask_counts[object_id] += int(mask.any())
                    frames += 1
            report.append({
                "start": start, "expected_frames": expected_frames, "tracked_frames": frames,
                "detections": detections, "frames_with_object_mask": mask_counts,
            })
    return {"stage": "gpu_tracking_diagnostic", "shots": report}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--label", action="append", required=True)
    args = parser.parse_args()
    if any(not label.strip().strip(".") for label in args.label):
        parser.error("--label cannot be empty")
    result = run(args.manifest, args.label)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if not any(shot["tracked_frames"] for shot in result["shots"]):
        raise SystemExit("No target objects were detected and tracked")
