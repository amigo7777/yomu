"""Experimental joint-paragraph generation with explicit abstention/fallback."""
from dataclasses import asdict, dataclass

from ..nlp.context import ContextBudgetError
from ..nlp.paragraph_context import ParagraphPartitionProfile, partition_two
from ..nlp.translation_quality import QualityProfile, TranslationQualityChecker
from .madlad import IncompleteWindowOutput
from .result import TranslationResult, WindowGeneration

WINDOW_PAIRS = frozenset({("ja", "ru"), ("ja", "en")})


@dataclass(frozen=True)
class PreparedWindow:
    source: tuple[str, ...]
    record: dict
    generation: WindowGeneration | None
    independent: tuple[TranslationResult | str, ...]


class ParagraphWindowTranslator:
    def __init__(self, engine, encoder, *, model: str, profile: ParagraphPartitionProfile | None = None):
        self.engine = engine
        self.encoder = encoder
        self.model = model
        self.profile = profile or ParagraphPartitionProfile()
        self.checker = TranslationQualityChecker(encoder, QualityProfile())

    def configuration(self):
        return {"max_paragraphs": 2, "overlap": False, "separator": "\n\n",
                "partition_profile": asdict(self.profile), "coverage_profile": asdict(self.checker.profile),
                "fallback": "paragraph_independent", "requires_complete_generation": True,
                "execution": "generate_joint_and_independent_then_release_madlad"}

    def _generate(self, source, lang, target_lang, record):
        try:
            generation = self.engine.translate_paragraph_window(source, lang, target_lang=target_lang)
        except ContextBudgetError as exc:
            record.update(reason="source_budget", error_message=str(exc)[:300])
            return None
        except IncompleteWindowOutput as exc:
            record.update(reason="incomplete_generation", error_message=str(exc)[:300])
            return None
        except Exception as exc:
            record.update(reason="generation_error", error_type=type(exc).__name__, error_message=str(exc)[:300])
            return None
        if (generation.provider != "madlad" or generation.model != self.model
                or generation.source_lang != lang or generation.target_lang != target_lang
                or generation.source_text != "\n\n".join(source)
                or type(generation.input_tokens) is not int or generation.input_tokens < 1
                or not isinstance(generation.translation, str) or not generation.translation.strip()):
            # A broken provider contract is not an ordinary ambiguous split.
            raise ValueError("Invalid joint generation provenance")
        record.update(input_tokens=generation.input_tokens, joint_translation=generation.translation)
        return generation

    def _resolve(self, source, generation, lang, target_lang, record):
        try:
            partition = partition_two(source, generation.translation, target_lang, self.encoder, self.profile)
            record["partition"] = asdict(partition)
        except Exception as exc:
            record.update(reason="partition_error", error_type=type(exc).__name__, error_message=str(exc)[:300])
            return None
        if partition.status != "accepted":
            record["reason"] = partition.reason
            return None

        try:
            checks = [self.checker.check(text, part.text, lang, target_lang)
                      for text, part in zip(source, partition.parts)]
            record["checks"] = checks
            if any(c["status"] != "no_flags" or c["checks"].get("semantic", {}).get("status") != "completed"
                   for c in checks):
                record["reason"] = "quality_guard"
                return None
        except Exception as exc:
            record.update(reason="quality_check_error", error_type=type(exc).__name__, error_message=str(exc)[:300])
            return None
        record.update(status="accepted", reason="partition_and_quality_guard_passed")
        # No fake per-paragraph generation groups: the two paragraphs were
        # generated jointly. Exact target slices are in the window record.
        return tuple(TranslationResult(text, part.text, lang, target_lang, "madlad", self.model, ())
                     for text, part in zip(source, partition.parts))

    def prepare_document(self, paragraphs, lang, *, target_lang) -> tuple[PreparedWindow, ...]:
        """Run all MT calls before any encoder calls; retain only strings and metadata."""
        if (lang, target_lang) not in WINDOW_PAIRS:
            raise ValueError("Experimental paragraph context supports JA->RU/EN")
        windows = []
        for i in range(0, len(paragraphs), 2):
            source = tuple(paragraphs[i:i+2])
            record = {"paragraph_indices": list(range(i, i + len(source))),
                      "status": "fallback" if len(source) == 2 else "independent",
                      "reason": "unpaired_paragraph" if len(source) == 1 else None}
            generation = self._generate(source, lang, target_lang, record) if len(source) == 2 else None
            independent = []
            for index, text in enumerate(source, i):
                try:
                    result = self.engine.translate_detailed(text, lang, target_lang=target_lang)
                    if (result.provider != "madlad" or result.model != self.model
                            or result.source_text != text or result.source_lang != lang
                            or result.target_lang != target_lang or not result.translation.strip()):
                        raise ValueError("Invalid independent translation provenance")
                    independent.append(result)
                except Exception as exc:
                    # Do not keep exception tracebacks (they may retain model tensors).
                    error = f"{type(exc).__name__}: {str(exc)[:300]}"
                    independent.append(error)
                    record.setdefault("independent_errors", []).append({"paragraph_index": index, "error": error})
            record["independent_translations"] = [r.translation if not isinstance(r, str) else None
                                                   for r in independent]
            windows.append(PreparedWindow(source, record, generation, tuple(independent)))
        return tuple(windows)

    def resolve_document(self, prepared, lang, *, target_lang):
        """Check already generated texts; no calls to the MT engine here.

        The CLI releases MADLAD before this phase. A rejected window uses
        the precomputed independent translations, not its suspect slices.
        """
        for window in prepared:
            record = window.record
            results = (self._resolve(window.source, window.generation, lang, target_lang, record)
                       if window.generation is not None else None)
            if results is None:
                results = window.independent
            for result in results:
                if isinstance(result, str):
                    raise RuntimeError(f"Independent fallback failed: {result}")
                yield result, record
