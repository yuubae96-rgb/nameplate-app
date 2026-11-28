"""Transport accepted chroma between adjacent source frames within one shot."""
import cv2
import numpy as np


class TemporalChroma:
    def __init__(self):
        self.previous = None
        self.flow = cv2.DISOpticalFlow_create(cv2.DISOPTICAL_FLOW_PRESET_FAST)

    def apply(self, source, chroma):
        gray = cv2.cvtColor(source, cv2.COLOR_BGR2GRAY)
        h, w = gray.shape
        size = (max(16, w // 2), max(16, h // 2))
        small = cv2.resize(gray, size, interpolation=cv2.INTER_AREA)
        if self.previous is not None:
            backward = self.flow.calc(small, self.previous, None)
            forward = self.flow.calc(self.previous, small, None)
            y, x = np.indices(small.shape, dtype=np.float32)
            mx = x + backward[:, :, 0]
            my = y + backward[:, :, 1]
            returned = cv2.remap(forward, mx, my, cv2.INTER_LINEAR)
            cycle = np.linalg.norm(backward + returned, axis=2)
            old = cv2.remap(self.previous, mx, my, cv2.INTER_LINEAR)
            residual = cv2.blur(cv2.absdiff(small, old), (3, 3))
            valid = (cycle < 1.0) & (residual < 12) & (mx >= 1) & (mx < size[0]-1) & (my >= 1) & (my < size[1]-1)
            flow = cv2.resize(backward, (w, h))
            gy, gx = self.grid
            warped = cv2.remap(self.color, gx + flow[:, :, 0] * w / size[0],
                               gy + flow[:, :, 1] * h / size[1], cv2.INTER_LINEAR)
            weight = cv2.resize(valid.astype(np.float32), (w, h))[:, :, None] * .985
            mixed = warped * weight + chroma * (1-weight)
        else:
            self.grid = np.indices(gray.shape, dtype=np.float32)
            mixed = chroma.astype(np.float32)
        self.previous = small
        self.color = mixed
        chroma[:] = np.rint(mixed).astype(np.uint8)
