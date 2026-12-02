FROM python:3.11-slim
ARG WITH_NLLB=1
ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /srv
RUN apt-get update && apt-get install -y --no-install-recommends build-essential && rm -rf /var/lib/apt/lists/*
COPY requirements.txt requirements-nllb.txt ./
RUN pip install -r requirements.txt
RUN if [ "$WITH_NLLB" = "1" ]; then pip install -r requirements-nllb.txt; fi
COPY app ./app
COPY scripts ./scripts
