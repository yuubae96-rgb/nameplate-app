FROM asia-southeast1-docker.pkg.dev/gen-lang-client-0662309151/mirai-color/engine:models-v1
USER root
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg && rm -rf /var/lib/apt/lists/*
RUN python -m pip install 'google-cloud-storage>=3,<4'
WORKDIR /app/mirai
COPY *.py ./
ENV MIRAI_TRACKING=sam2 HF_HOME=/opt/huggingface
ENTRYPOINT ["python","/app/mirai/cloud_worker.py"]
