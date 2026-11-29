"""Bridge a prepared shot to an initialized SAM 2.1 video predictor."""
from pathlib import Path
import subprocess
import tempfile
from contextlib import contextmanager


def track_shot(predictor, video, frame_count, prompts):
    """Yield (shot-local frame index, {object id: boolean mask}) in order.

    Prompts are (shot-local frame index, object id, pixel-space xyxy box).
    All masks remain separate so the compositor can resolve occlusion using
    evidence from the current shot.
    """
    if frame_count < 1:
        raise ValueError("A shot must contain at least one frame")
    prompts = list(prompts)
    if not prompts or any(not 0 <= frame < frame_count for frame, _, _ in prompts):
        raise ValueError("A shot needs in-range tracking prompts")

    with jpeg_frames(video, frame_count) as directory:
        yield from track_directory(predictor, directory, frame_count, prompts)


@contextmanager
def jpeg_frames(video, frame_count):
    with tempfile.TemporaryDirectory() as directory:
        subprocess.run(
            ["ffmpeg", "-nostdin", "-hide_banner", "-v", "error", "-xerror",
             "-i", str(video), "-map", "0:V:0", "-vsync", "0",
             "-q:v", "2", "-start_number", "0", str(Path(directory) / "%08d.jpg")],
            check=True,
        )
        if len(list(Path(directory).glob("*.jpg"))) != frame_count:
            raise ValueError("Prepared shot frame count differs from its manifest")

        yield Path(directory)


def track_directory(predictor, directory, frame_count, prompts):
    state = predictor.init_state(video_path=str(directory), offload_video_to_cpu=True)
    for frame, object_id, box in sorted(prompts, key=lambda prompt: prompt[0]):
        predictor.add_new_points_or_box(
            inference_state=state, frame_idx=frame, obj_id=object_id, box=box,
        )

    covered = 0
    for frame, object_ids, logits in predictor.propagate_in_video(
        state, start_frame_idx=0,
    ):
        if frame != covered or frame >= frame_count:
            raise ValueError(f"Unexpected tracked frame {frame}; expected {covered}")
        masks = {}
        for i, object_id in enumerate(object_ids):
            mask = (logits[i] > 0).cpu().numpy()
            if mask.ndim != 3 or mask.shape[0] != 1:
                raise ValueError(f"Unexpected mask dimensions for object {object_id}")
            masks[int(object_id)] = mask[0]
        covered += 1
        yield frame, masks
    if covered != frame_count:
        raise ValueError(f"Tracked {covered} of {frame_count} frames")
