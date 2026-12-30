# lawdoc — 固定化法律文书构建镜像
FROM python:3.12-slim

ENV TZ=UTC PYTHONHASHSEED=0 LC_ALL=C.UTF-8 LANG=C.UTF-8
ENV SOURCE_DATE_EPOCH=1767225600

RUN apt-get update && apt-get install -y --no-install-recommends \
      poppler-utils librsvg2-bin libcairo2 libpango-1.0-0 libpangocairo-1.0-0 \
      fonts-noto-cjk nodejs npm \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt package.json ./
RUN pip install --no-cache-dir -r requirements.txt && npm install --no-audit --no-fund
COPY . /app

ENTRYPOINT ["python", "/app/bin/lawdoc"]
CMD ["version"]
