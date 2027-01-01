"""Обогащение словаря русскими значениями с помощью модели.

Порядок работы:
  1. python -m scripts.enrich sample --lang ja            # 150 слов, запись в базу (status=auto) и CSV для проверки
  2. откройте /tmp/enrich_sample.csv, заполните колонки verdict (ok / bad) и при необходимости corrected_ru
  3. python -m scripts.enrich import-review /tmp/enrich_sample.csv
  4. python -m scripts.enrich run --lang ja --limit 2000   # основная партия (можно прерывать и запускать снова)

Команды: sample, run, export, import-review, compare (сравнение моделей на одном и том же наборе слов). Ключ ANTHROPIC_API_KEY берётся из .env.
Запуск в Docker:  docker compose exec api python -m scripts.enrich sample --lang ja
"""
import argparse
import csv
import sys
from collections import defaultdict

from sqlalchemy import func, select

from app.db import SessionLocal, engine
from app.migrate import require_schema_head
from app.enrich import core
from app.kb.models import Enrichment, KanjiEntry
from app.models import DictEntry


def _word_items(db, lang: str, limit: int, redo: bool, random: bool, any_level: bool = False,
                levels: list[str] | None = None, stable: bool = False) -> list[dict]:
    done = set(db.scalars(select(Enrichment.key).where(Enrichment.kind == "word", Enrichment.lang == lang)))
    q = select(DictEntry).where(DictEntry.lang == lang)
    if levels:
        q = q.where(DictEntry.level.in_(levels))
    elif not any_level:
        q = q.where(DictEntry.level.is_not(None))
    if stable:  # один и тот же набор слов при каждом запуске (для сравнения моделей)
        q = q.order_by(func.md5(DictEntry.headword), DictEntry.id)
    else:
        q = q.order_by(func.random() if random else DictEntry.level, DictEntry.id)
    grouped: dict[str, dict] = {}
    for e in db.scalars(q):
        if (e.glosses or {}).get("ru"):
            continue
        if e.headword in done and not redo:
            continue
        if e.headword not in grouped and len(grouped) >= limit:
            if random:
                continue
            break
        g = grouped.setdefault(e.headword, {"id": e.headword, "key": e.headword, "level": e.level, "entries": []})
        if len(g["entries"]) < 3:
            g["entries"].append({"reading": e.reading, "en": (e.glosses or {}).get("en", [])})
    items = [g for g in grouped.values() if any(x["en"] for x in g["entries"])]
    return items[:limit]


def _kanji_items(db, limit: int, redo: bool, random: bool) -> list[dict]:
    done = set(db.scalars(select(Enrichment.key).where(Enrichment.kind == "kanji")))
    q = select(KanjiEntry).order_by(func.random() if random else KanjiEntry.grade.is_(None), KanjiEntry.grade)
    items = []
    for k in db.scalars(q):
        if k.meanings_ru or (k.literal in done and not redo) or not k.meanings_en:
            continue
        items.append({"id": k.literal, "key": k.literal, "en": k.meanings_en, "on": k.on_readings,
                      "kun": k.kun_readings, "strokes": k.strokes})
        if len(items) >= limit:
            break
    return items


def _save(db, kind, lang, items, ok, failed, model, redo):
    by_id = {it["id"]: it for it in items}
    for rid, v in ok.items():
        row = db.scalar(select(Enrichment).where(Enrichment.kind == kind, Enrichment.lang == lang, Enrichment.key == rid))
        it = by_id[rid]
        reading = (it.get("entries") or [{}])[0].get("reading") if kind == "word" else None
        if row and row.status == "reviewed" and not redo:
            continue
        if not row:
            row = Enrichment(kind=kind, lang=lang, key=rid)
            db.add(row)
        row.reading, row.ru, row.confidence, row.note = reading, v["ru"], v["confidence"], v["note"] or None
        row.status, row.model, row.prompt_version = "auto", model, core.PROMPT_VERSION
    db.commit()
    for rid, err in failed.items():
        print(f"  пропущено {rid}: {err}", file=sys.stderr)


def _levels(args) -> list[str] | None:
    raw = getattr(args, "levels", None)
    return [x.strip().upper() for x in raw.split(",") if x.strip()] if raw else None


def _compare(args) -> None:
    """Прогон текущей модели по фиксированному набору слов без записи в базу. Для сравнения моделей."""
    from app.enrich import llm

    require_schema_head(engine)
    with SessionLocal() as db:
        items = _word_items(db, args.lang, args.size, True, False, args.all, _levels(args), stable=True)
    if not items:
        sys.exit("Нет слов: проверьте, что импортированы JMdict и уровни (или добавьте --all).")
    complete, model = llm.make_complete(), llm.model_name()
    by_id = {it["id"]: it for it in items}
    rows = []
    for i, chunk in enumerate(core.batches(items, args.batch_size), 1):
        ok, failed = core.enrich_batch(complete, "word", args.lang, chunk)
        print(f"пачка {i}: готово {len(ok)}, ошибок {len(failed)}")
        for it in chunk:
            v = ok.get(it["id"])
            e = (by_id[it["id"]]["entries"] or [{}])[0]
            rows.append({
                "key": it["key"], "reading": e.get("reading") or "", "level": it.get("level") or "",
                "english": "; ".join((e.get("en") or [])[:6]), "model": model,
                "ru": " | ".join(v["ru"]) if v else "", "confidence": v["confidence"] if v else "",
                "note": v["note"] if v else "", "error": failed.get(it["id"], ""),
            })
    with open(args.out, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    print(f"Модель {model}: {len(rows)} слов -> {args.out} (в базу ничего не записано)")


def _run(args, limit: int, random: bool) -> list[str]:
    from app.enrich import llm

    require_schema_head(engine)
    kind = args.kind
    saved: list[str] = []
    with SessionLocal() as db:
        if kind == "kanji":
            items = _kanji_items(db, limit, args.redo, random)
        else:
            items = _word_items(db, args.lang, limit, args.redo, random, args.all, _levels(args),
                                getattr(args, "cmd", "") == "compare")
        if not items:
            total = db.scalar(select(func.count()).select_from(DictEntry).where(DictEntry.lang == args.lang))
            leveled = db.scalar(select(func.count()).select_from(DictEntry).where(
                DictEntry.lang == args.lang, DictEntry.level.is_not(None)))
            print(f"Нечего обогащать. В словаре ({args.lang}) записей: {total}, из них с уровнем JLPT/TOPIK: {leveled}.")
            if not total:
                print("Словарь пуст: сначала импортируйте JMdict (scripts.import_jmdict).")
            elif not leveled and kind == "word" and not args.all:
                print("Уровни не проставлены: импортируйте их (scripts.import_levels) или запустите с флагом --all.")
            return saved
        est = core.estimate(kind, args.lang, items, args.batch_size)
        print(f"К обработке: {est['items']} ({est['batches']} запросов, ≈{est['input_tokens']} входных и "
              f"≈{est['output_tokens']} выходных токенов, оценка грубая)")
        if args.dry_run:
            print("Пробный запуск (--dry-run): модель не вызывалась, в базу ничего не записано.")
            return saved
        complete, model = llm.make_complete(), llm.model_name()
        n_ok = n_fail = 0
        for i, chunk in enumerate(core.batches(items, args.batch_size), 1):
            ok, failed = core.enrich_batch(complete, kind, args.lang, chunk)
            _save(db, kind, args.lang, chunk, ok, failed, model, args.redo)
            saved += list(ok)
            n_ok, n_fail = n_ok + len(ok), n_fail + len(failed)
            print(f"пачка {i}: готово {len(ok)}, ошибок {len(failed)}")
        print(f"Итого: сохранено {n_ok}, ошибок {n_fail}")
    return saved


def _export(path: str, kind: str, lang: str, keys: list[str] | None = None) -> int:
    with SessionLocal() as db:
        q = select(Enrichment).where(Enrichment.kind == kind, Enrichment.lang == lang).order_by(Enrichment.id)
        if keys is not None:
            q = q.where(Enrichment.key.in_(keys))
        rows = db.scalars(q).all()
        en: dict[str, list[str]] = defaultdict(list)
        lv: dict[str, str | None] = {}
        if kind == "word":
            for e in db.scalars(select(DictEntry).where(DictEntry.lang == lang, DictEntry.headword.in_([r.key for r in rows]))):
                en[e.headword] += (e.glosses or {}).get("en", [])[:4]
                lv[e.headword] = e.level
        else:
            for k in db.scalars(select(KanjiEntry).where(KanjiEntry.literal.in_([r.key for r in rows]))):
                en[k.literal] = k.meanings_en[:6]
        with open(path, "w", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, core.REVIEW_COLUMNS)
            w.writeheader()
            for r in rows:
                w.writerow({
                    "id": r.id, "kind": r.kind, "lang": r.lang, "key": r.key, "reading": r.reading or "",
                    "level": lv.get(r.key) or "", "english": "; ".join(en.get(r.key, [])[:6]),
                    "ru": " | ".join(r.ru), "confidence": r.confidence, "note": r.note or "", "verdict": "", "corrected_ru": "",
                })
    return len(rows)


def _import_review(path: str) -> None:
    ok = bad = fix = skip = 0
    with SessionLocal() as db, open(path, encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            action, vals = core.parse_verdict(row.get("verdict", ""), row.get("corrected_ru", ""))
            if action is None or action == "unknown":
                skip += 1
                continue
            e = db.get(Enrichment, int(row["id"]))
            if not e:
                skip += 1
                continue
            if action == "ok":
                e.status, ok = "reviewed", ok + 1
            elif action == "bad":
                e.status, bad = "rejected", bad + 1
            else:
                e.ru, e.status, fix = vals, "reviewed", fix + 1
        db.commit()
    print(f"Принято: {ok}, исправлено: {fix}, отклонено: {bad}, пропущено: {skip}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("sample", "run", "export", "compare"):
        p = sub.add_parser(name)
        p.add_argument("--lang", default="ja", choices=["ja", "ko"])
        p.add_argument("--kind", default="word", choices=["word", "kanji"])
        if name != "export":
            p.add_argument("--levels", help="только эти уровни, например N5,N4,N3 (или TOPIK1,TOPIK2)")
            p.add_argument("--batch-size", type=int, default=25)
            p.add_argument("--dry-run", action="store_true", help="только оценить объём, модель не вызывать")
            p.add_argument("--all", action="store_true", help="брать и слова без уровня (если уровни не импортированы)")
            p.add_argument("--redo", action="store_true", help="перегенерировать уже обработанные (проверенные не трогает)")
        if name == "sample":
            p.add_argument("--size", type=int, default=150)
            p.add_argument("--out", default="/tmp/enrich_sample.csv")
        if name == "compare":
            p.add_argument("--size", type=int, default=100)
            p.add_argument("--out", default="/tmp/enrich_compare.csv")
        if name == "run":
            p.add_argument("--limit", type=int, default=500)
        if name == "export":
            p.add_argument("--out", default="/tmp/enrich_export.csv")
    r = sub.add_parser("import-review")
    r.add_argument("path")
    args = ap.parse_args()

    if args.cmd == "import-review":
        _import_review(args.path)
        return
    if args.cmd == "export":
        print(f"Выгружено строк: {_export(args.out, args.kind, args.lang)} → {args.out}")
        return
    if args.cmd == "compare":
        _compare(args)
        return
    if args.kind == "kanji" and args.lang != "ja":
        sys.exit("Иероглифы есть только для японского")
    if args.cmd == "sample":
        keys = _run(args, args.size, random=True)
        if keys:
            print(f"Выгружено строк: {_export(args.out, args.kind, args.lang, keys)} → {args.out}")
            print("Заполните verdict (ok / bad) и при необходимости corrected_ru, затем: python -m scripts.enrich import-review", args.out)
    else:
        _run(args, args.limit, random=False)


if __name__ == "__main__":
    main()
