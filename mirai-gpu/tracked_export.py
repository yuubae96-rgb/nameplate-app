"""Use SAM masks to stabilize chroma for small, semantically uniform regions."""
from pathlib import Path
import json
import os
import tempfile

import cv2
import numpy as np

class MaskSet(dict):
    def __init__(self, masks, names):
        super().__init__(masks)
        self.names = names


def cache_masks(root, shot, models, destination):
    destination.mkdir()
    names = {}
    count = 0
    for frame, masks in shot_masks(root, shot, models):
        if frame != count:
            raise ValueError("Tracking cache has a frame gap")
        np.savez_compressed(destination / f"{frame:08d}.npz", **{str(k): v for k, v in masks.items()})
        names.update(masks.names)
        count += 1
    if count != shot["end_exclusive"] - shot["start"]:
        raise ValueError("Incomplete tracking cache")
    return names


def read_masks(directory, frame):
    with np.load(directory / f"{frame:08d}.npz", allow_pickle=False) as data:
        return {int(k): data[k].astype(bool) for k in data.files}


def shot_masks(root, shot, models):
    from PIL import Image
    import torch
    from gpu_tracking import detect
    from track_shot import jpeg_frames, track_directory

    processor, detector, predictor = models
    count = shot["end_exclusive"] - shot["start"]
    labels = json.loads(os.getenv("MIRAI_OBJECT_LABELS", '["human face", "human hand", "hair", "person", "hat", "clothing", "lantern", "ball", "flag", "airplane", "vehicle", "building", "tree", "sky", "water"]'))
    if not isinstance(labels, list) or not labels or any(not isinstance(label, str) or not label.strip() for label in labels):
        raise ValueError("MIRAI_OBJECT_LABELS must be a nonempty JSON list of labels")
    refs = shot["references"]
    previous = {}
    next_id = 1
    with torch.inference_mode(), jpeg_frames(root / shot["restored"], count) as frames:
        for i, ref in enumerate(refs):
            start = ref["frame"] - shot["start"]
            stop = refs[i + 1]["frame"] - shot["start"] if i + 1 < len(refs) else count
            with Image.open(root / ref["image"]) as image:
                detections = detect(processor, detector, image.convert("RGB"), labels)
            objects, next_id = associate(detections, previous, next_id)
            previous = {}
            if not objects:
                for frame in range(start, stop):
                    yield frame, MaskSet({}, {})
                continue
            with tempfile.TemporaryDirectory() as temporary:
                directory = Path(temporary)
                for j in range(stop - start):
                    (directory / f"{j:08d}.jpg").symlink_to(frames / f"{start+j:08d}.jpg")
                prompts = [(0, oid, np.asarray(d["box"], dtype=np.float32)) for oid, d in objects.items()]
                for j, masks in track_directory(predictor, directory, stop - start, prompts):
                    if j == stop - start - 1:
                        for oid, mask in masks.items():
                            x = np.flatnonzero(mask.any(axis=0))
                            y = np.flatnonzero(mask.any(axis=1))
                            if x.size and y.size:
                                previous[oid] = {"label": objects[oid]["label"],
                                                 "box": [x[0], y[0], x[-1]+1, y[-1]+1]}
                    yield start + j, MaskSet(masks, {oid: d["label"] for oid, d in objects.items()})


def associate(detections, previous, next_id):
    from gpu_tracking import box_iou

    remaining = dict(previous)
    objects = {}
    for detection in detections:
        scores = [(box_iou(detection["box"], old["box"]), oid)
                  for oid, old in remaining.items() if old["label"] == detection["label"]]
        score, oid = max(scores, default=(0, None))
        if score >= .4:
            del remaining[oid]
        else:
            oid = next_id
            next_id += 1
        objects[oid] = detection
    return objects, next_id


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
