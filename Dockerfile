FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    RECALLFORGE_DATA_DIR=/home/agent/.recallforge-data

RUN apt-get update \
    && apt-get install -y --no-install-recommends git bash \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --uid 1000 agent \
    && install -d -o agent -g agent /workspace "$RECALLFORGE_DATA_DIR"

# 只在构建时挂载打包所需文件。离线演示需要运行 pytest。
RUN --mount=type=bind,target=/src,rw \
    python -m pip install --no-cache-dir /src "pytest>=7" \
    && python -m pip check

USER agent
WORKDIR /workspace
ENTRYPOINT ["recallforge"]
