"""Conservative grayscale preprocessing and shot reference selection."""
import cv2
import numpy as np

def restore(frame):
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    denoised = cv2.fastNlMeansDenoising(gray, None, 3, 7, 21)
    lo, hi = np.percentile(denoised, [1, 99])
    if hi - lo > 20:
        adjusted = np.clip((denoised.astype(np.float32)-lo)*235/(hi-lo)+10,0,255)
        denoised = cv2.addWeighted(denoised, .65, adjusted.astype(np.uint8), .35, 0)
    return cv2.cvtColor(denoised, cv2.COLOR_GRAY2BGR)

def reference_indices(start, end, minimum=36):
    """Half-open shot interval; never duplicate frames in short shots."""
    if end <= start:
        raise ValueError("Empty shot")
    return np.linspace(start, end-1, min(minimum,end-start)).round().astype(int).tolist()

def detect_shots(path):
    from scenedetect import detect, ContentDetector
    cap = cv2.VideoCapture(str(path))
    try:
        count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    finally:
        cap.release()
    if count <= 0:
        raise ValueError("Unreadable video")
    scenes = detect(str(path), ContentDetector(), start_in_scene=True)
    cuts = sorted({0,count,*[s.get_frames() for s,e in scenes if 0<s.get_frames()<count]})
    return [(a,b) for a,b in zip(cuts,cuts[1:])]

def plan(path):
    return [{"start":a,"end":b,"references":reference_indices(a,b)} for a,b in detect_shots(path)]
