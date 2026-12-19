"""Optional API alignment with process-local model and bounded concurrency."""
from dataclasses import asdict
from contextlib import contextmanager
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
_provider = None
# Enable only pairs with a supported source segmenter and an implemented target segmenter.
SUPPORTED_ALIGNMENT_PAIRS = frozenset({("ja", "ru"), ("ja", "en")})


@contextmanager
def embedding_session():
    """Share one lazy encoder and one non-blocking inference slot per API process."""
    global _provider
    if not _lock.acquire(blocking=False):
        yield None
        return
    try:
        if _provider is None:
            _provider = LabseEmbeddingProvider(
                settings.translation_alignment_model,
                batch_size=settings.translation_alignment_batch_size,
                local_files_only=settings.translation_alignment_local_files_only)
        yield _provider
    finally:
        _lock.release()


def alignment_requested(lang: str, text: str, target_lang: str = "ru") -> bool:
    return (settings.translation_alignment_enabled
            and (lang, target_lang) in SUPPORTED_ALIGNMENT_PAIRS
            and len(text) <= settings.translation_alignment_max_chars
            and settings.translation_provider in ("madlad", "nllb")
            and settings.translation_fallback.strip().lower() in ("", "madlad", "nllb"))


def try_alignment(result: TranslationResult) -> dict | None:
    global _aligner
    try:
        if (result.source_lang, result.target_lang) not in SUPPORTED_ALIGNMENT_PAIRS:
            return None
        if len(result.translation) > settings.translation_alignment_max_chars * 4:
            return None
        with embedding_session() as provider:
            if provider is None:
                return None
            if _aligner is None:
                # Keep the existing ja->ru scoring; use the same provisional
                # character-length prior for ja->en until corpus calibration.
                _aligner = TranslationAligner(provider, profile=AlignmentProfile(length_ratio=2))
            value = asdict(_aligner.align(result))
            value["offset_encoding"] = "unicode_codepoint"
            return value
    except Exception:
        log.exception("Optional alignment failed")
        return None
