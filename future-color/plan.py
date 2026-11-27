"""Future Color: first-stage shot detection and reference planning.
No color output is claimed by this stage.
"""
import argparse, json
from pathlib import Path
import cv2
import numpy as np

def plan(path, threshold=0.65):
    cap=cv2.VideoCapture(str(path))
    if not cap.isOpened():
        raise ValueError("Cannot open input")
    fps=cap.get(cv2.CAP_PROP_FPS)
    if not np.isfinite(fps) or fps<=0:
        cap.release()
        raise ValueError("Invalid FPS")
    starts=[0]
    prev=None
    n=0
    try:
        while True:
            ok, frame=cap.read()
            if not ok: break
            gray=cv2.cvtColor(cv2.resize(frame,(320,180)),cv2.COLOR_BGR2GRAY)
            hist=cv2.calcHist([gray],[0],None,[64],[0,256])
            cv2.normalize(hist,hist,alpha=1,norm_type=cv2.NORM_L1)
            if prev is not None and cv2.compareHist(prev,hist,cv2.HISTCMP_BHATTACHARYYA)>threshold:
                starts.append(n)
            prev=hist
            n+=1
    finally:
        cap.release()
    if not n: raise ValueError("No decoded frames")
    shots=[]
    for a,b in zip(starts,starts[1:]+[n]):
        refs=np.unique(np.rint(np.linspace(a,b-1,min(36,b-a))).astype(int)).tolist()
        shots.append(dict(start=a,end_exclusive=b,references=refs,short_shot=b-a<36))
    return dict(fps=fps,frames=n,shots=shots,status="plan_only",quality_verified=False)

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("input",type=Path)
    p.add_argument("output",type=Path)
    args=p.parse_args()
    args.output.write_text(json.dumps(plan(args.input),indent=2),encoding="utf-8")
