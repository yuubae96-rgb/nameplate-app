"""Transfer spatial chroma only between matching, shot-local object masks.

Optical flow supplies coordinates, never permission to paint across an object
boundary. Unknown/ambiguous pixels are reported, not silently certified.
"""
import cv2
import numpy as np


def partition(masks, shape):
    """Give smaller regions priority (face inside person); background is id 0."""
    labels = np.zeros(shape, np.int32)
    for oid, mask in sorted(masks.items(), key=lambda pair: int(pair[1].sum()), reverse=True):
        mask = np.asarray(mask, dtype=bool)
        if mask.shape != shape or int(oid) <= 0:
            raise ValueError("Invalid shot-local object mask")
        labels[mask] = int(oid)
    return labels


def gather(frame, reference, target_labels, reference_labels, direct=False):
    gray, chroma = reference
    h, w = gray.shape
    target = cv2.cvtColor(cv2.resize(frame, (w, h)), cv2.COLOR_BGR2GRAY)
    source_ids = cv2.resize(reference_labels.astype(np.float32), (w, h), interpolation=cv2.INTER_NEAREST)
    target_ids = cv2.resize(target_labels.astype(np.float32), (w, h), interpolation=cv2.INTER_NEAREST)
    if direct:
        return chroma.astype(np.float32), (source_ids == target_ids).astype(np.float32)
    forward = cv2.calcOpticalFlowFarneback(target, gray, None, .5, 4, 21, 3, 5, 1.2, 0)
    reverse = cv2.calcOpticalFlowFarneback(gray, target, None, .5, 4, 21, 3, 5, 1.2, 0)
    yy, xx = np.mgrid[:h, :w].astype(np.float32)
    mx, my = xx + forward[:, :, 0], yy + forward[:, :, 1]
    # Pixel footprints extend half a pixel beyond their centers. Clamp within
    # that footprint; tiny subpixel shifts must not erase the image border.
    in_frame = (mx >= -.5) & (mx <= w-.5) & (my >= -.5) & (my <= h-.5)
    mx, my = np.clip(mx, 0, w-1), np.clip(my, 0, h-1)
    def remap(a, interpolation=cv2.INTER_LINEAR):
        return cv2.remap(a, mx, my, interpolation, borderMode=cv2.BORDER_REPLICATE)
    back = remap(reverse)
    residual = np.linalg.norm(forward + back, axis=2)
    difference = np.abs(target.astype(np.float32) - remap(gray).astype(np.float32))
    valid = (in_frame
             & (residual <= 1.5) & (difference <= 24)
             & (remap(source_ids, cv2.INTER_NEAREST) == target_ids))
    # Mask-normalized interpolation prevents the bilinear sampler mixing colors
    # from the neighboring object even when its nearest label matches.
    sampled = np.zeros((h, w, 2), np.float32)
    for oid in np.unique(target_ids):
        source_mask = (source_ids == oid).astype(np.float32)
        support = remap(source_mask)
        values = remap(chroma.astype(np.float32) * source_mask[..., None])
        region = (target_ids == oid) & (support >= .99)
        sampled[region] = values[region] / support[region, None]
        valid[target_ids == oid] &= region[target_ids == oid]
    confidence = valid.astype(np.float32) / (1 + residual + difference/24)
    return sampled, confidence


def fill_contour_gaps(chroma, painted, labels, luminance, radius=2):
    """Extend only nearby, similarly bright evidence inside the same contour."""
    count = 0
    for oid in np.unique(labels):
        region = labels == oid
        if not (region & ~painted).any():
            continue
        yy,xx=np.where(region)
        y0,y1,x0,x1=int(yy.min()),int(yy.max())+1,int(xx.min()),int(xx.max())+1
        region=region[y0:y1,x0:x1]
        valid=painted[y0:y1,x0:x1] & region
        if not valid.any():
            continue
        distance,nearest=cv2.distanceTransformWithLabels((~valid).astype(np.uint8),cv2.DIST_L2,5,labelType=cv2.DIST_LABEL_PIXEL)
        palette=np.zeros((int(nearest.max())+1,2),np.float32)
        brightness=np.zeros(len(palette),np.float32)
        local=chroma[y0:y1,x0:x1]; light=luminance[y0:y1,x0:x1]
        palette[nearest[valid]]=local[valid]
        brightness[nearest[valid]]=light[valid]
        fill=region & ~painted[y0:y1,x0:x1] & (distance<=radius) & (np.abs(light.astype(np.float32)-brightness[nearest])<=18)
        local[fill]=palette[nearest[fill]]
        painted[y0:y1,x0:x1][fill]=True
        count+=int(fill.sum())
    return count


def render(frame, references, masks, reference_masks, anchors, target_frame=None, audit=None, uniform_palettes=None):
    """references: iterable of (gray/chroma pair, reference frame id, weight)."""
    labels = partition(masks, frame.shape[:2])
    numerator = np.zeros((*frame.shape[:2], 2), np.float32)
    denominator = np.zeros(frame.shape[:2], np.float32)
    for reference, frame_id, weight in references:
        source_labels = partition(reference_masks[frame_id], frame.shape[:2])
        color, confidence = gather(frame, reference, labels, source_labels, direct=target_frame == frame_id)
        # Upscale within each object's low-resolution support, then clip to its
        # full-resolution mask. This avoids color interpolation across contours.
        low_ids = cv2.resize(labels.astype(np.float32), (color.shape[1], color.shape[0]), interpolation=cv2.INTER_NEAREST)
        for oid in np.unique(labels):
            region = labels == oid
            support = confidence * (low_ids == oid)
            norm = cv2.resize(support, (frame.shape[1], frame.shape[0]))
            values = cv2.resize(color * support[..., None], (frame.shape[1], frame.shape[0]))
            good = region & (norm > 1e-4)
            numerator[good] += values[good] * weight
            denominator[good] += norm[good] * weight
    painted = denominator > 1e-4
    lab = cv2.cvtColor(frame, cv2.COLOR_BGR2LAB)
    chroma = np.full((*frame.shape[:2], 2), 128., np.float32)
    chroma[painted] = numerator[painted] / denominator[painted, None]
    filled=fill_contour_gaps(chroma,painted,labels,lab[:,:,0],radius=max(2,round(min(frame.shape[:2])/240)))
    from palette_evidence import fill_uniform_surfaces
    uniform_evidence=fill_uniform_surfaces(chroma,painted,labels,uniform_palettes or {})
    # Neutral motifs, white clouds and black details are legitimate parts of a
    # colored object. Preserve them and measure expected color spatially.
    colored_support = np.linalg.norm(chroma-128, axis=2) >= 5
    if audit is not None:
        audit["expected_colored"] = painted & (np.linalg.norm(chroma-128, axis=2) >= 10)
        audit["local_fill_pixels"] = filled
        audit["uniform_palette_evidence"] = uniform_evidence
    for oid in np.unique(labels):
        if oid == 0:
            continue
        region = (labels == oid) & painted
        interior = cv2.erode(region.astype(np.uint8), np.ones((3, 3), np.uint8)).astype(bool)
        if not interior.any():
            continue
        median = np.median(chroma[interior], axis=0)
        if oid not in anchors:
            anchors[oid] = median.copy()
        delta = anchors[oid] - median
        if np.linalg.norm(delta) > 6:
            current, target = median-128, anchors[oid]-128
            current_norm, target_norm = np.linalg.norm(current), np.linalg.norm(target)
            if current_norm >= 5 and target_norm >= 5:
                cosine = float(np.dot(current,target)/(current_norm*target_norm))
                sine = float((current[0]*target[1]-current[1]*target[0])/(current_norm*target_norm))
                rotation = np.array([[cosine,-sine],[sine,cosine]],np.float32)
                selected = region & colored_support
                vectors = chroma[selected]-128
                magnitude = np.linalg.norm(vectors,axis=1)
                desired = magnitude*np.clip(target_norm/current_norm,.25,2.)
                desired[magnitude>=10] = np.maximum(desired[magnitude>=10],8.)
                chroma[selected] = (vectors @ rotation.T)*(desired/np.maximum(magnitude,1e-6))[:,None]+128
    lab[:, :, 1:] = np.clip(chroma, 0, 255).astype(np.uint8)
    result = cv2.cvtColor(lab, cv2.COLOR_LAB2BGR)
    result[~painted] = frame[~painted]
    return result, painted, labels


def frame_quality(source, output, painted, labels, names, previous=None, anchors=None, expected_colored=None):
    lab = cv2.cvtColor(output, cv2.COLOR_BGR2LAB).astype(np.float32)
    source_lab = cv2.cvtColor(source, cv2.COLOR_BGR2LAB).astype(np.float32)
    reasons, objects = [], {}
    missing = float((~painted).mean())
    if missing > .02:
        reasons.append("unmapped_pixels")
    outside = int(np.any(output[~painted] != source[~painted], axis=1).sum())
    if outside:
        reasons.append("outside_mask_changes")
    luminance = float(np.abs(lab[:, :, 0] - source_lab[:, :, 0]).mean())
    if luminance > 3:
        reasons.append("luminance_drift")
    if expected_colored is not None:
        expected_colored = np.asarray(expected_colored, dtype=bool)
        if expected_colored.shape != painted.shape:
            raise ValueError("Expected-color evidence has wrong dimensions")
        expected_colored = expected_colored & (source_lab[:,:,0] >= 15) & (source_lab[:,:,0] <= 240)
        if expected_colored.any() and float((np.linalg.norm(lab[expected_colored,1:]-128,axis=1)<5).mean()) > .05:
            reasons.append("missing_expected_color")
    for oid in np.unique(labels):
        if not oid:
            continue
        region = labels == oid
        coverage = float(painted[region].mean())
        if coverage < .98:
            reasons.append(f"object_{oid}_coverage")
        valid = region & painted
        if not valid.any():
            continue
        median = np.median(lab[valid, 1:], axis=0)
        trusted_colored = expected_colored is not None or (anchors and int(oid) in anchors and np.linalg.norm(np.asarray(anchors[int(oid)])-128) >= 10)
        if trusted_colored:
            expected = valid & expected_colored if expected_colored is not None else valid
            interior = cv2.erode(expected.astype(np.uint8), np.ones((3,3),np.uint8)).astype(bool)
            if interior.any() and float((np.linalg.norm(lab[interior,1:]-128,axis=1) < 5).mean()) > .05:
                reasons.append(f"object_{oid}_missing_color")
        name = names.get(int(oid), "unknown").lower()
        blue = int((valid & (lab[:, :, 2] < 123)).sum()) if any(x in name for x in ("face", "hand", "skin")) else 0
        if blue:
            reasons.append(f"object_{oid}_blue_skin")
        if previous and int(oid) in previous and np.linalg.norm(median - previous[int(oid)]) > 12:
            reasons.append(f"object_{oid}_color_jump")
        objects[int(oid)] = median.tolist()
    return {"passed": not reasons, "reasons": reasons, "unmapped_fraction": missing,
            "outside_mask_changes": outside, "mean_luminance_error": luminance,
            "objects": objects}
