"""Сравнение моделей перевода на ваших предложениях.

  docker compose cp sample.txt api:/tmp/sample.txt     # по одному предложению в строке
  docker compose exec api python -m scripts.compare_models ja /tmp/sample.txt

Модели запускаются по очереди (память освобождается между ними). Для каждой выводится перевод,
время и пиковая видеопамять. Для сравнения Claude задайте ANTHROPIC_API_KEY (он добавится третьей колонкой).
"""
import gc
import sys
import time

from app.nlp.textcheck import looks_degenerate


def run(provider, lang: str, lines: list[str]) -> tuple[list[str], float, float]:
    import torch

    if torch.cuda.is_available():
        torch.cuda.reset_peak_memory_stats()
    provider.translate(lines[0], lang)  # прогрев: загрузка модели не входит в замер
    t0 = time.time()
    out = [provider.translate(l, lang) for l in lines]
    dt = time.time() - t0
    peak = torch.cuda.max_memory_allocated() / 2**30 if torch.cuda.is_available() else 0.0
    return out, dt, peak


def main(lang: str, path: str) -> None:
    from app.config import settings
    from app.providers.madlad import MadladTranslator
    from app.providers.nllb import NllbTranslator

    lines = [l.strip() for l in open(path, encoding="utf-8") if l.strip()]
    makers = {"nllb": NllbTranslator, "madlad": MadladTranslator}
    if settings.anthropic_api_key:
        from app.providers.claude import ClaudeProvider

        makers["claude"] = ClaudeProvider
    results: dict[str, list[str]] = {}
    stats = []
    for name, make in makers.items():
        print(f"== {name}: загрузка и перевод…", file=sys.stderr)
        prov = make()
        try:
            results[name], dt, peak = run(prov, lang, lines)
            stats.append(f"{name}: {dt:.1f} с на {len(lines)} предложений, пик видеопамяти {peak:.1f} ГБ")
        except Exception as e:  # noqa: BLE001
            results[name] = [f"[ошибка: {e}]"] * len(lines)
            stats.append(f"{name}: ошибка — {e}")
        del prov
        gc.collect()
        try:
            import torch

            torch.cuda.empty_cache()
        except Exception:  # noqa: BLE001
            pass
    for i, src in enumerate(lines):
        print(f"\n### {i + 1}. {src}")
        for name, outs in results.items():
            flag = "  ⚠ повтор или обрыв" if looks_degenerate(outs[i], src) else ""
            print(f"- {name}: {outs[i]}{flag}")
    print("\n## Сбои перевода (зацикливание, пустой или слишком длинный ответ)")
    for name, outs in results.items():
        bad = sum(looks_degenerate(o, src) for o, src in zip(outs, lines))
        print(f"- {name}: {bad} из {len(lines)}")
    print("\n## Скорость и память")
    for s in stats:
        print("-", s)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
