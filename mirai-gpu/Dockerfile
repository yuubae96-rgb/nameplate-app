ARG MODEL_IMAGE
FROM ${MODEL_IMAGE}
USER root
RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app/mirai
COPY prepare_video.py track_shot.py gpu_tracking.py run-tracking-check.sh ./
ENV HF_HOME=/opt/huggingface
ENTRYPOINT ["/bin/sh", "/app/mirai/run-tracking-check.sh"]
