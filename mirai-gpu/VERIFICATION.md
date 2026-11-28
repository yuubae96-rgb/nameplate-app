# Verification record ? 2026-11-28

Confirmed on Cloud Shell:

- Eight CPU pipeline regression tests passed (OpenCV/NumPy/Pillow).
- Four gateway regression tests passed (Flask test client; cloud dependencies mocked).
- A 2-second, 60-frame grayscale clip was cut from the existing real-footage
  `mirai-check.zip` original. The prepared manifest contained one shot and 36
  distinct reference images.
- Worker build `210012cd-0487-48e4-8046-69e876b02cfb` succeeded.
- Gateway build `3ba1c619-f32f-45a4-8a44-1a57cc2488be` succeeded.
- A Singapore test job `mirai-mask-v2-check` was deployed. Its first execution
  failed because the cloned job specified `/app/cloud_worker.py`. Updating the
  command argument to `/app/mirai/cloud_worker.py` corrected that launch issue.
- The subsequent execution `mirai-mask-v2-check-tb2xh` reached AI reference
  generation. Its final result is not yet recorded in this file.
- A gateway test revision was requested with zero production traffic.

Not established by these checks: completion of the real-footage GPU run,
production promotion, full-length video quality, arbitrary-object recall, soft
hair matting, historically correct colors, or satisfaction of all Mirai standards.

The worker and gateway tests use different scopes. Passing 12 regression tests
is not equivalent to passing a real-footage integration test.
