"""Apply shot-local reference chroma to tracked masks and measure the result."""
from collections import defaultdict

import cv2
import numpy as np

from quality_check import composite, inspect


def object_palette(references):
    """Build stable colors from aligned BGR reference images and matching masks.

    Each reference is (image, masks_by_object_id). Use only interior pixels to
    reduce contamination from neighbors and AI boundary artifacts.
    """
    samples = defaultdict(list)
    for image, masks in references:
        lab = cv2.cvtColor(image, cv2.COLOR_BGR2LAB)
        for object_id, mask in masks.items():
            mask = validate_mask(mask, image.shape[:2])
            interior = cv2.erode(mask.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0
            if interior.any():
                samples[object_id].append(np.median(lab[interior, 1:], axis=0))
    return {object_id: np.median(values, axis=0) for object_id, values in samples.items()}


def validate_mask(mask, shape):
    mask = np.asarray(mask, dtype=bool)
    if mask.shape != shape:
        raise ValueError(f"Mask dimensions {mask.shape} do not match frame {shape}")
    return mask


def grade_frame(source, masks, palette, front_to_back):
    """Return the rendered frame and diagnostics using explicit occlusion order.

    A tracked region with no trusted reference occupies its place in the
    occlusion order, so color behind it cannot bleed through it.
    """
    if len(front_to_back) != len(masks) or set(front_to_back) != set(masks):
        raise ValueError("Occlusion order must cover each tracked object once")
    occupied = np.zeros(source.shape[:2], dtype=bool)
    expected_chroma = np.zeros_like(occupied)
    layers = []
    uncolored_objects = []
    for object_id in front_to_back:
        mask = validate_mask(masks[object_id], occupied.shape)
        visible = mask & ~occupied
        occupied |= mask
        if not visible.any():
            continue
        chroma = palette.get(object_id)
        if chroma is None:
            uncolored_objects.append(object_id)
            continue
        layers.append((visible, chroma))
        if np.linalg.norm(chroma - 128) >= 10:
            distance = cv2.distanceTransform(visible.astype(np.uint8), cv2.DIST_L2, 3)
            expected_chroma |= distance >= 2

    output, painted = composite(source, layers)
    report = inspect(source, output, painted)
    if expected_chroma.any():
        lab = cv2.cvtColor(output, cv2.COLOR_BGR2LAB).astype(np.float32)
        chroma = np.linalg.norm(lab[:, :, 1:] - 128, axis=2)
        report["missing_color_pixels"] = int((expected_chroma & (chroma < 5)).sum())
    else:
        report["missing_color_pixels"] = 0
    report["uncolored_objects"] = uncolored_objects
    return output, report
