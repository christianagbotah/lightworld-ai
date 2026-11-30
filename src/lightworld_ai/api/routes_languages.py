"""Language endpoints (DIRECTIVE 006 Task 5).

  * ``GET /languages``            - the registry with honest capability data.
  * ``GET /languages/preferences``/ ``PATCH`` - per-user language preference.
  * ``POST /languages/evaluate``  - the anti-fabrication evaluation contract
    in action: metrics ONLY from verified items; Ghanaian languages return
    a structured ``not-evaluable`` result until verified corpora exist.
  * ``GET /languages/speech``     - speech capability (honestly none today).
  * ``GET /languages/evaluation/status`` - the DIRECTIVE 011 review-workflow
    status per priority language: engineering fixtures vs native-speaker
    review state and the RECORDED genuine blockers (aggregate only; no
    item content, answer keys or reviewer identities are ever exposed).
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lightworld_ai.api.deps import AuthContext, get_current_user, get_db
from lightworld_ai.languages import evaluation as language_evaluation
from lightworld_ai.languages.evaluation import build_speech_provider
from lightworld_ai.languages.multilingual import validate_preference
from lightworld_ai.languages.registry import as_public_list, language_for
from lightworld_ai.languages.review_workflow import (
    PRIORITY_LANGUAGES,
    workflow_status_for_language,
)
from lightworld_ai.models import (
    AuditEventModel,
    UserLanguagePreferenceModel,
    utcnow,
)

router = APIRouter(prefix="/languages", tags=["languages"])


@router.get("")
async def list_languages(
    _user: AuthContext = Depends(get_current_user),
) -> list[dict[str, object]]:
    """The language registry with honest, per-capability metadata."""
    return as_public_list()


class LanguagePreferenceRequest(BaseModel):
    primary_language: str = Field(min_length=2, max_length=16)
    fallback_language: str = Field(default="en", min_length=2, max_length=16)


def _preference_public(row: UserLanguagePreferenceModel) -> dict[str, object]:
    return {
        "user_id": row.user_id,
        "primary_language": row.primary_language,
        "fallback_language": row.fallback_language,
        "updated_at": row.updated_at.isoformat() if row.updated_at else "",
    }


@router.get("/preferences")
async def get_preferences(
    user: AuthContext = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    row = (
        await session.execute(
            select(UserLanguagePreferenceModel).where(
                UserLanguagePreferenceModel.user_id == user.user_id
            )
        )
    ).scalar_one_or_none()
    if row is None:
        return {
            "user_id": user.user_id,
            "primary_language": "en",
            "fallback_language": "en",
            "updated_at": "",
        }
    return _preference_public(row)


@router.patch("/preferences")
async def update_preferences(
    body: LanguagePreferenceRequest,
    request: Request,
    user: AuthContext = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    """Set the user's primary and fallback language (registry-validated).

    Selecting a corpus-pending Ghanaian language is ALLOWED - preference is
    a routing and planning decision, not a capability claim; the chat
    pipeline handles it with honest not-yet-verified instructions.
    """
    ok, reason = validate_preference(body.primary_language, body.fallback_language)
    if not ok:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=reason)
    row = (
        await session.execute(
            select(UserLanguagePreferenceModel).where(
                UserLanguagePreferenceModel.user_id == user.user_id
            )
        )
    ).scalar_one_or_none()
    if row is None:
        row = UserLanguagePreferenceModel(
            user_id=user.user_id,
            tenant_id=user.tenant_id,
            primary_language=body.primary_language.lower(),
            fallback_language=body.fallback_language.lower(),
        )
    else:
        row.primary_language = body.primary_language.lower()
        row.fallback_language = body.fallback_language.lower()
        row.updated_at = utcnow()
    session.add(row)
    session.add(
        AuditEventModel(
            tenant_id=user.tenant_id,
            actor=user.email,
            action="languages.preference_updated",
            detail={
                "primary": body.primary_language.lower(),
                "fallback": body.fallback_language.lower(),
            },
        )
    )
    await session.commit()
    return _preference_public(row)


class LanguageEvaluateRequest(BaseModel):
    language: str = Field(min_length=2, max_length=16)


@router.post("/evaluate")
async def evaluate_language(
    body: LanguageEvaluateRequest,
    _user: AuthContext = Depends(get_current_user),
) -> dict[str, object]:
    """The anti-fabrication language evaluation contract.

    Metrics are produced ONLY from verified-origin benchmark items in the
    requested language. Today no Ghanaian language has verified items, so
    the response is a structured ``not-evaluable`` verdict - never a
    fabricated accuracy figure.
    """
    spec = language_for(body.language)
    if spec is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            detail=f"unknown language code: {body.language}",
        )
    # The platform holds no verified Ghanaian-language items yet; the call
    # passes empty item sets on purpose so the contract decides.
    outcome = language_evaluation.evaluate_language_capability(
        spec.code, verified_items=[], synthetic_items=[]
    )
    return {
        "language": outcome.language,
        "evaluable": outcome.evaluable,
        "verified_items": outcome.verified_items,
        "metrics": outcome.metrics,
        "reason": outcome.reason,
        "profile": language_evaluation.language_eval_profile(spec),
    }


@router.get("/evaluation/status")
async def evaluation_workflow_status(
    _user: AuthContext = Depends(get_current_user),
) -> dict[str, object]:
    """Per-language evaluation WORKFLOW status (DIRECTIVE 011 Task 3).

    Reports, per priority language: which surfaces are engineering
    fixtures (pipeline smoke tests only), how many items are
    native-speaker-reviewed, how many reviewers are registered, how many
    items are scoreable under the rights gate - and the RECORDED genuine
    blockers keeping the language unevaluated. Aggregate data only; no
    item content, answer keys or reviewer identities are exposed.
    """
    statuses = [
        workflow_status_for_language(spec)
        for spec in (language_for(code) for code in PRIORITY_LANGUAGES)
        if spec is not None
    ]
    return {
        "languages": [s.to_dict() for s in statuses],
        "capability_claimed": False,
        "note": (
            "Engineering fixtures never yield capability claims; the "
            "native-speaker review panel and licensed corpora are the "
            "recorded blockers (protocol §6)."
        ),
    }


@router.get("/speech")
async def speech_capabilities(
    request: Request,
    _user: AuthContext = Depends(get_current_user),
) -> dict[str, object]:
    """Speech recognition / synthesis capability (honestly none today)."""
    provider = build_speech_provider(request.app.state.settings)
    recognition = provider.transcribe(b"", language="en")
    synthesis = provider.synthesize("", language="en")
    return {
        "recognition": {
            "available": recognition.available,
            "provider": recognition.provider,
            "detail": recognition.detail,
        },
        "synthesis": {
            "available": synthesis.available,
            "provider": synthesis.provider,
            "detail": synthesis.detail,
        },
        "note": (
            "Speech interfaces are declared seams; no engine is configured "
            "and none is simulated. Future engines must pass an honest "
            "capability probe before they are served here."
        ),
    }
