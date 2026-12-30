# 法墨 lawdoc studio — 法律文书工作台镜像
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 LAWDOC_STUDIO_DATA=/data
WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends libgl1 libglib2.0-0 libgomp1 librsvg2-bin fonts-noto-cjk \
    && rm -rf /var/lib/apt/lists/*

COPY studio/requirements.txt /app/studio/requirements.txt
ARG PIP_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple
RUN pip install --no-cache-dir -r /app/studio/requirements.txt -i ${PIP_INDEX_URL}
COPY studio /app/studio
COPY tools /app/tools

VOLUME /data
EXPOSE 3120

CMD ["python", "-m", "uvicorn", "main:app", "--app-dir", "/app/studio", "--host", "0.0.0.0", "--port", "3120"]
