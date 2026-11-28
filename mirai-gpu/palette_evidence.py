"""Conservative, shot-local evidence for uniformly colored tracked objects."""
import numpy as np


class UniformPaletteEvidence:
    def __init__(self):
        self.observations = {}

    def observe(self, object_id, frame_id, pixels):
        pixels = np.asarray(pixels, dtype=np.float32)
        if pixels.ndim != 2 or pixels.shape[1] != 2:
            raise ValueError("Expected N by 2 Lab chroma samples")
        if not np.isfinite(pixels).all() or ((pixels < 0) | (pixels > 255)).any():
            raise ValueError("Invalid Lab chroma evidence")
        if int(object_id) <= 0:
            raise ValueError("Background cannot establish an object palette")
        if len(pixels) < 3:
            return
        center = np.median(pixels, axis=0)
        # Include every visible pixel: a small colored rim or motif must
        # disqualify the object rather than be discarded as an outlier.
        spread = float(np.linalg.norm(pixels-center, axis=1).max())
        self.observations.setdefault(int(object_id), {})[int(frame_id)] = (center, spread)

    def palettes(self, minimum_frames=2, maximum_radius=8.):
        if minimum_frames < 2 or maximum_radius <= 0:
            raise ValueError("Uniform palettes need multiple frames and a positive tolerance")
        result = {}
        for object_id, frames in self.observations.items():
            if len(frames) < minimum_frames:
                continue
            values = list(frames.values())
            centers = np.asarray([center for center, _ in values])
            center = np.median(centers, axis=0)
            drift = np.linalg.norm(centers-center, axis=1)
            radius = float(max(spread+float(d) for (_,spread), d in zip(values,drift)))
            if radius <= maximum_radius:
                result[object_id] = {"chroma": center, "source_frames": sorted(frames),
                                     "maximum_radius": radius, "tolerance": float(maximum_radius)}
        return result


def fill_uniform_surfaces(chroma, painted, labels, palettes):
    """Fill holes only for the same ID with uniform multi-frame evidence.

    Never overwrite mapped pixels, infer a missing object ID, or flatten an
    object with a colored rim or pattern. Luminance is not modified here.
    """
    if chroma.shape != (*painted.shape, 2) or labels.shape != painted.shape:
        raise ValueError("Palette fill dimensions disagree")
    evidence_used = []
    for object_id, evidence in palettes.items():
        if int(object_id) <= 0 or len(set(evidence["source_frames"])) < 2:
            continue
        region = labels == int(object_id)
        missing = region & ~painted
        if not missing.any():
            continue
        center = np.asarray(evidence["chroma"], dtype=np.float32)
        if center.shape != (2,) or not np.isfinite(center).all():
            raise ValueError("Invalid uniform palette")
        known = region & painted
        if known.any() and float(np.linalg.norm(chroma[known]-center,axis=1).max()) > evidence["tolerance"]+1:
            continue
        chroma[missing] = center
        painted[missing] = True
        evidence_used.append({"object_id": int(object_id), "filled_pixels": int(missing.sum()),
                              "source_frames": evidence["source_frames"],
                              "maximum_radius": evidence["maximum_radius"]})
    return evidence_used
