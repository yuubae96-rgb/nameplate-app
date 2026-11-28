# Mirai mask-transfer-v2

This is a development release, not a declaration that every Mirai requirement
has passed. Real-footage GPU validation and human inspection are required.

## Changes

- Preserve the source snapshot before deployment. Deployment configuration is
  backed up separately in ~/mirai-backups on Cloud Shell.
- Apply shot-local grayscale deflicker, denoising and conservative tone/sharpness
  adjustment before selecting references. Scratch reconstruction is not included.
- Select at least 36 distinct reference frames per shot, with a maximum gap of
  12 frames. Shots shorter than 36 frames use all available distinct frames.
- Keep Grounding DINO/SAM object identities and masks local to a shot. The label
  vocabulary is configurable via MIRAI_OBJECT_LABELS; arbitrary-object discovery
  and complete recall are not guaranteed.
- Track every decoded frame and restrict chroma transfer to matching source and
  target object IDs, with forward/backward flow consistency and brightness gates.
- Keep spatial chroma detail rather than painting each face/clothing object a
  flat color. Stabilize object chroma medians against shot reference samples.
- Inspect each pre-encoding frame for evidence gaps, uncovered object regions,
  unexpected changes, low chroma, blue skin and temporal color jumps.
- Repair failing frames with new aligned AI references, at most two attempts per
  frame and MIRAI_MAX_FRAME_REPAIRS per shot (default 12). Stop publication when
  a frame still fails. Budget exhaustion does not count as completion.
- Save per-frame JSONL diagnostics and a summary. The summary explicitly records
  that semantic color correctness and manual review remain unverified.

## Verification

Run `python -m unittest -v test_pipeline` in this directory with OpenCV, NumPy and
Pillow installed, then run a staged GPU job on real black-and-white footage.
The regression suite uses synthetic fixtures and does not establish AI recall,
historical color accuracy, hair matting, flag accuracy or real-video quality.

## Deployment

Build using the included Dockerfile in the existing Singapore Artifact Registry.
Keep the previous image digest and job/service YAML exports for rollback. Do not
redirect production to a candidate image until regression and staged GPU tests
have been inspected. Existing gateway authentication and bucket policies remain
required; this release does not change credentials or public access.
