"""Use SAM masks to stabilize chroma for small, semantically uniform regions."""
import cv2
import numpy as np


def shot_masks(root, shot, models):
    from PIL import Image
    import torch
    from gpu_tracking import detect
    from track_shot import track_shot

    processor, detector, predictor = models
    count = shot["end_exclusive"] - shot["start"]
    with torch.inference_mode():
        with Image.open(root / shot["references"][0]["image"]) as image:
            detections = detect(processor, detector, image.convert("RGB"),
                                ["human face", "human hand", "hair"])
        prompts = [(0, i, np.asarray(d["box"], dtype=np.float32))
                   for i, d in enumerate(detections, 1)]
        if prompts:
            yield from track_shot(predictor, root / shot["restored"], count, prompts)
        else:
            for i in range(count):
                yield i, {}


def stabilize(chroma, masks, anchors, is_reference):
    """Correct chroma drift only within unambiguous visible object interiors."""
    occupied = np.zeros(chroma.shape[:2], dtype=np.uint16)
    for mask in masks.values():
        if mask.shape != occupied.shape:
            raise ValueError("Tracking and render dimensions differ")
        occupied += mask
    for object_id, mask in masks.items():
        visible = mask & (occupied == 1)
        interior = cv2.erode(visible.astype(np.uint8), np.ones((3, 3), np.uint8)).astype(bool)
        if not interior.any():
            continue
        current = np.median(chroma[interior], axis=0)
        if object_id not in anchors:
            if is_reference:
                anchors[object_id] = current
            continue
        delta = anchors[object_id] - current
        if np.linalg.norm(delta) > 4:
            chroma[interior] = np.clip(chroma[interior] + delta, 0, 255).astype(np.uint8)
    return chroma
