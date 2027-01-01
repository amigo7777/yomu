FROM python:3.11-slim AS dependencies
ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /srv
RUN apt-get update && apt-get install -y --no-install-recommends build-essential && rm -rf /var/lib/apt/lists/*
COPY requirements.txt requirements-db.txt requirements-ml.txt ./
RUN pip install -r requirements.txt

# Real API/worker without the large translation runtime, for infrastructure
# smoke tests ONLY. Normal Compose uses the final production stage below.
FROM dependencies AS application
COPY app ./app
COPY scripts ./scripts
COPY alembic.ini ./
COPY migrations ./migrations

FROM dependencies AS production
RUN pip install -r requirements-ml.txt
COPY --from=application /srv/app ./app
COPY --from=application /srv/scripts ./scripts
COPY --from=application /srv/alembic.ini ./alembic.ini
COPY --from=application /srv/migrations ./migrations
