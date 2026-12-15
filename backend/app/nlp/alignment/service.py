"""Optional API alignment with process-local model and bounded concurrency."""
from dataclasses import asdict
import logging
from threading import Lock
from ...config import settings
from ...providers.result import TranslationResult
from .aligner import TranslationAligner
from .labse import LabseEmbeddingProvider
from .scorer import AlignmentProfile

log = logging.getLogger(__name__)
_lock = Lock()
_aligner = None


def alignment_requested(lang: str, text: str) -> bool:
    return (settings.translation_alignment_enabled and lang == "ja"
            and len(text) <= settings.translation_alignment_max_chars
            and settings.translation_provider in ("madlad", "nllb")
            and settings.translation_fallback.strip().lower() in ("", "madlad", "nllb"))


def try_alignment(result: TranslationResult) -> dict | None:
    global _aligner
    if not _lock.acquire(blocking=False):
        return None
    try:
        if len(result.translation) > settings.translation_alignment_max_chars * 4:
            return None
        if _aligner is None:
            _aligner = TranslationAligner(
                LabseEmbeddingProvider(settings.translation_alignment_model,
                    batch_size=settings.translation_alignment_batch_size,
                    local_files_only=settings.translation_alignment_local_files_only),
                profile=AlignmentProfile(length_ratio=2))
        value = asdict(_aligner.align(result))
        value["offset_encoding"] = "unicode_codepoint"
        return value
    except Exception:
        log.exception("Optional alignment failed")
        return None
    finally:
        _lock.release()
