"""Mask-aware chroma compositing and measurable quality checks."""
import cv2
import numpy as np

def composite(source, layers):
    lab = cv2.cvtColor(source, cv2.COLOR_BGR2LAB).astype(np.float32)
    occupied = np.zeros(source.shape[:2], dtype=bool)
    for mask, chroma in layers:
        mask = np.asarray(mask, dtype=bool) & ~occupied
        if not mask.any():
            continue
        alpha = cv2.distanceTransform(mask.astype(np.uint8), cv2.DIST_L2, 3)
        alpha = np.clip(alpha / 2, 0, 1)[...,None]
        target = np.broadcast_to(np.asarray(chroma,dtype=np.float32), lab[:,:,1:].shape)
        lab[:,:,1:] = lab[:,:,1:]*(1-alpha)+target*alpha
        occupied |= mask
    result = cv2.cvtColor(np.clip(lab,0,255).astype(np.uint8),cv2.COLOR_LAB2BGR)
    result[~occupied] = source[~occupied]
    return result, occupied

def inspect(source, output, mask):
    changed = np.any(source != output,axis=2)
    a = cv2.cvtColor(source,cv2.COLOR_BGR2LAB).astype(np.float32)
    b = cv2.cvtColor(output,cv2.COLOR_BGR2LAB).astype(np.float32)
    chroma = np.linalg.norm(b[:,:,1:]-128,axis=2)
    return {"outside_mask_changes":int((changed & ~mask).sum()),
            "low_chroma_inside":float((mask & (chroma<5)).sum()/max(mask.sum(),1)),
            "mean_luminance_error":float(np.abs(a[:,:,0]-b[:,:,0]).mean())}
