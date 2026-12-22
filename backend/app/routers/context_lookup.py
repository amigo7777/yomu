"""Explicit contextual lookup; independent of the legacy /lookup and /translate."""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from .. import nlp
from ..config import settings
from ..context_lookup_schemas import (
    ContextLookupIn, ContextLookupOut, LexicalEvidenceOut,
    SemanticEvidenceOut, WordAlignmentOut,
)
from ..db import get_db
from ..deps import get_current_user
from ..kb.candidates import DictionaryCandidateGenerator
from ..models import User
from ..nlp.wsd import build_context, phrase_occurrences, word_occurrences
from ..nlp.wsd.service import analyze_context
from ..nlp.expressions import recognize as recognize_expressions

router = APIRouter(tags=["dictionary"])
_RETURNED_SPANS = 5


@router.post("/lookup/context", response_model=ContextLookupOut,
             responses={401: {"description": "Authentication required"}},
             summary="Analyze a selected source word or phrase")
def context_lookup(body: ContextLookupIn, db: Session = Depends(get_db),
                   user: User = Depends(get_current_user)):
    # Derive token data on the server from the exact selected text. In a book
    # paragraph, equal surfaces at distinct offsets are distinct occurrences.
    tokens = nlp.analyze(body.lang, body.text)
    is_phrase = body.source_kind == "phrase"
    try:
        occurrences = (phrase_occurrences(body.text, tokens, body.text[body.source_start:body.source_end])
                       if is_phrase else word_occurrences(body.text, tokens))
        index = next((i for i, occurrence in enumerate(occurrences)
                      if (occurrence.start, occurrence.end) == (body.source_start, body.source_end)), None)
        if index is None:
            raise ValueError("Selection does not match the requested token or phrase boundaries")
        context = build_context(
            body.text, body.lang, occurrences, index, translation=body.translation,
            target_lang=body.target_lang, alignment=body.alignment.model_dump() if body.alignment else None)
        expressions = recognize_expressions(body.lang, body.text, tokens, body.target_lang,
                                            (body.source_start, body.source_end))
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc

    candidates = [] if is_phrase else DictionaryCandidateGenerator(db).generate(body.lang, context.occurrence.token)
    # Free the read-only transaction/connection before potentially slow model inference.
    db.rollback()
    evidence = analyze_context(context, candidates, body.mode)
    lexical = LexicalEvidenceOut.model_validate(evidence.lexical)
    semantic = SemanticEvidenceOut.model_validate(evidence.semantic) if evidence.semantic else None
    word_alignment = None
    if evidence.word_alignment is not None:
        value = evidence.word_alignment
        # The algorithm scores ALL competitors; only the response is shortened.
        word_alignment = WordAlignmentOut(
            status=value.status, reason=value.reason, profile=value.profile,
            ranked_spans=value.ranked_spans[:_RETURNED_SPANS], span_count=len(value.ranked_spans),
            margin=value.margin, suggested_span=value.suggested_span,
            suggested_candidate_index=value.suggested_candidate_index,
            candidate_reason=value.candidate_reason, candidate_margin=value.candidate_margin,
            embedding_text_count=value.embedding_text_count)
    stage = word_alignment or semantic or lexical
    return ContextLookupOut(
        source_kind=body.source_kind, mode=body.mode, status=stage.status,
        reason=stage.reason, context=context, lexical=lexical, semantic=semantic,
        word_alignment=word_alignment,
        embedding_model=settings.translation_alignment_model if body.mode != "lexical" else None,
        expressions=expressions)
