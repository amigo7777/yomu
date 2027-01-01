import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from . import models  # noqa: F401  (регистрирует таблицы)
from .config import settings
from .db import Base, SessionLocal, engine
from .routers import adaptive, auth, books, context_lookup, dictionary, difficulty, expressions, grammar_reference, reprocess, statistics, study, translate, vocab
from .storage import ensure_bucket
from .providers import validate_translation_configuration

logging.basicConfig(level=logging.INFO)


@asynccontextmanager
async def lifespan(app: FastAPI):
    validate_translation_configuration()
    Base.metadata.create_all(engine)  # для прототипа; позже — миграции Alembic
    from .vocab_store import backfill_legacy_vocab

    # Additive stage 7.7 migration. Fail startup if it cannot complete rather
    # than serving a partially migrated personal dictionary.
    logging.info("Personal vocabulary legacy values migrated: %s", backfill_legacy_vocab(engine))
    ensure_bucket()
    try:
        from .kb.seed import load_seed

        with SessionLocal() as db:
            load_seed(db)
    except Exception:  # noqa: BLE001
        logging.exception("Не удалось загрузить справочник служебных слов")
    yield


app = FastAPI(title="Yomu API", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in settings.cors_origins.split(",") if o.strip()],
    allow_methods=["*"],
    allow_headers=["*"],
)

for r in (auth.router, books.router, reprocess.router, dictionary.router,
          context_lookup.router, expressions.router, grammar_reference.router, translate.router, vocab.router, statistics.router, study.router, difficulty.router, adaptive.router):
    app.include_router(r, prefix="/api")


@app.get("/api/health")
def health():
    return {"ok": True}
