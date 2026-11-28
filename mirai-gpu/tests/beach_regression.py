"""Compare two exports of the same 597-frame beach fixture, without generating images."""
import argparse
import json

import cv2
import numpy as np


def measure(path):
    # Ground patch in the original 736x556 raster. Garment patches are small
    # interior samples on the same moving kimono at three reviewed timestamps.
    garment = {75: (407, 314), 105: (382, 312), 135: (215, 315)}
    ground = []
    fabric = []
    capture = cv2.VideoCapture(path)
    index = 0
    try:
        while True:
            ok, frame = capture.read()
            if not ok:
                break
            if frame.shape[:2] != (556, 736):
                raise ValueError("Expected the reviewed beach clip at 736x556")
            if index in garment or 240 <= index <= 330:
                ab = cv2.cvtColor(frame, cv2.COLOR_BGR2LAB)[:, :, 1:]
                if index in garment:
                    x, y = garment[index]
                    fabric.append(np.median(ab[y-3:y+4, x-3:x+4], axis=(0, 1)))
                if 240 <= index <= 330:
                    ground.append(np.median(ab[495:520, 300:370], axis=(0, 1)))
            index += 1
        if index != 597 or abs(capture.get(cv2.CAP_PROP_FPS) - 30) > .01:
            raise ValueError("Expected 597 decoded frames at 30 fps")
    finally:
        capture.release()
    return {"sand_ab_range": np.ptp(ground, axis=0).tolist(),
            "kimono_ab_samples": np.asarray(fabric).tolist()}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("previous")
    parser.add_argument("candidate")
    args = parser.parse_args()
    print(json.dumps({"previous": measure(args.previous), "candidate": measure(args.candidate)}, indent=2))
