"""Native-speaker review workflow for Ghanaian language evaluation
(DIRECTIVE 011 Task 3 - implements the workflow prescribed by
docs/research/LANGUAGE_EVALUATION_PROTOCOL.md).

This module is the REVIEW WORKFLOW code the protocol requires the public
repository to carry. It implements:

* Reviewer records (protocol §3.1): per-language recruitment with region/
  dialect, years of literacy, named-or-pseudonymous choice, recorded
  consent, and a compensation agreement recorded BEFORE any review work.
* Per-item review tasks (protocol §3.2): fluency, correctness,
  difficulty, sensitivity and rights - each with an explicit verdict
  (accept/reject/revise) and a reason string. Two reviewers per language
  minimum; disagreements are resolved by a third reviewer.
* Append-only review log (protocol §3.3): ``reviews/YYYY-MM-<language>.jsonl``
  OUTSIDE the public repository - the log refuses to operate on paths
  inside the public repo tree; corrections are NEW entries, never edits.
* Corpus item construction (protocol §5): stable ids, coverage categories,
  difficulty labels and provenance blocks with rights gates
  (``approved_uses`` empty means unverified and unscoreable).
* Aggregate statistics ONLY (protocol §4): counts and agreement rates.
  No item content, answer key, or reviewer identity beyond what was
  consented ever leaves the confidential side.

Anti-fabrication rules (binding, unchanged):
* Engineering fixtures are labelled ``engineering-fixture`` and can only
  exercise PIPELINE behaviour; they can never yield a capability claim.
* Native-speaker-reviewed items are the ONLY path to a capability claim,
  and their review status is reported per language - today all five
  priority languages are blocked on reviewer participation and dataset
  permissions, and those blockers are recorded as data, not prose.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from lightworld_ai.languages.registry import LanguageSpec, language_for

# The five protocol priority languages.
PRIORITY_LANGUAGES: tuple[str, ...] = ("tw", "ee", "gaa", "fat", "dag")

# Protocol §5 coverage categories (minimum for beta readiness).
COVERAGE_CATEGORIES: tuple[str, ...] = (
    "everyday-commerce",
    "civic-information",
    "arithmetic-in-language",
    "conversational",
    "formal-register",
)

DIFFICULTY_LABELS: tuple[str, ...] = ("trivial", "suitable", "expert-only")

# Protocol §3.2 review tasks - each needs an explicit verdict.
REVIEW_TASKS: tuple[str, ...] = (
    "fluency",
    "correctness",
    "difficulty",
    "sensitivity",
    "rights",
)

VERDICTS: tuple[str, ...] = ("accept", "reject", "revise")

ORIGIN_ENGINEERING = "engineering-fixture"
ORIGIN_NATIVE_REVIEWED = "native-speaker-reviewed"
ORIGIN_SYNTHETIC = "synthetic"

_item_id_re = re.compile(r"^(tw|ee|gaa|fat|dag)-[a-z0-9-]+-\d+$")


class ReviewWorkflowError(RuntimeError):
    """The review workflow refused an operation (fail-closed)."""


# ---------------------------------------------------------------------------
# §3.1 reviewer records
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class ReviewerProfile:
    """One recruited native-speaker reviewer (protocol §3.1)."""

    reviewer_id: str
    language: str
    region_or_dialect: str
    years_of_literacy: int
    identity_mode: str  # named | pseudonymous
    consent_recorded: bool
    consent_text_version: str
    compensation_agreed: bool
    compensation_rate: str
    compensation_scope: str
    compensation_method: str

    def to_public_dict(self) -> dict[str, object]:
        """Aggregate-safe projection (no identity, no compensation terms)."""
        return {
            "reviewer_id": self.reviewer_id,
            "language": self.language,
            "identity_mode": self.identity_mode,
            "consent_recorded": self.consent_recorded,
            "compensation_agreed": self.compensation_agreed,
        }


def register_reviewer(
    *,
    reviewer_id: str,
    language: str,
    region_or_dialect: str,
    years_of_literacy: int,
    identity_mode: str,
    consent_text_version: str,
    compensation_rate: str,
    compensation_scope: str,
    compensation_method: str,
) -> ReviewerProfile:
    """Recruit one reviewer with consent + compensation agreed up front.

    Protocol §3.1: compensation is agreed BEFORE the review and consent
    must be recorded. A reviewer without consent or without a compensation
    agreement is refused - unpaid "volunteer" review is not allowed.
    """
    spec = language_for(language)
    if spec is None:
        raise ReviewWorkflowError(f"unknown language code: {language!r}")
    if identity_mode not in ("named", "pseudonymous"):
        raise ReviewWorkflowError(
            f"identity_mode must be 'named' or 'pseudonymous', not {identity_mode!r}"
        )
    if years_of_literacy < 1:
        raise ReviewWorkflowError("reviewer must be literate in the language")
    if not reviewer_id.strip() or not consent_text_version.strip():
        raise ReviewWorkflowError("reviewer id and consent text version required")
    if not compensation_rate.strip() or not compensation_scope.strip():
        raise ReviewWorkflowError(
            "compensation rate and scope must be agreed BEFORE review work"
        )
    return ReviewerProfile(
        reviewer_id=reviewer_id.strip(),
        language=spec.code,
        region_or_dialect=region_or_dialect.strip(),
        years_of_literacy=int(years_of_literacy),
        identity_mode=identity_mode,
        consent_recorded=True,
        consent_text_version=consent_text_version.strip(),
        compensation_agreed=True,
        compensation_rate=compensation_rate.strip(),
        compensation_scope=compensation_scope.strip(),
        compensation_method=compensation_method.strip(),
    )


# ---------------------------------------------------------------------------
# §3.2 per-item review decisions
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class ReviewCheck:
    """One protocol §3.2 task verdict on one item."""

    task: str
    verdict: str
    reason: str

    def to_dict(self) -> dict[str, str]:
        return {"task": self.task, "verdict": self.verdict, "reason": self.reason}


@dataclass(frozen=True)
class ItemReviewDecision:
    """A reviewer's full decision on one item (append-only log entry)."""

    item_id: str
    language: str
    reviewer_id: str
    checks: tuple[ReviewCheck, ...]
    decided_at: str
    correction_of: str = ""

    def to_dict(self) -> dict[str, object]:
        return {
            "item_id": self.item_id,
            "language": self.language,
            "reviewer_id": self.reviewer_id,
            "checks": [c.to_dict() for c in self.checks],
            "decided_at": self.decided_at,
            "correction_of": self.correction_of,
        }


def record_item_decision(
    *,
    item_id: str,
    language: str,
    reviewer_id: str,
    check_inputs: dict[str, tuple[str, str]],
    correction_of: str = "",
) -> ItemReviewDecision:
    """Record one reviewer decision with ALL five protocol tasks.

    ``check_inputs`` maps task name -> (verdict, reason) and must cover
    fluency, correctness, difficulty, sensitivity and rights exactly.
    """
    spec = language_for(language)
    if spec is None:
        raise ReviewWorkflowError(f"unknown language code: {language!r}")
    if set(check_inputs) != set(REVIEW_TASKS):
        missing = sorted(set(REVIEW_TASKS) - set(check_inputs))
        raise ReviewWorkflowError(
            f"review of {item_id} missing protocol tasks: {missing}"
        )
    checks: list[ReviewCheck] = []
    for task in REVIEW_TASKS:
        verdict, reason = check_inputs[task]
        if verdict not in VERDICTS:
            raise ReviewWorkflowError(
                f"task {task}: verdict must be one of {VERDICTS}, not {verdict!r}"
            )
        if not reason.strip():
            raise ReviewWorkflowError(f"task {task}: a reason string is required")
        checks.append(ReviewCheck(task=task, verdict=verdict, reason=reason.strip()))
    return ItemReviewDecision(
        item_id=item_id,
        language=spec.code,
        reviewer_id=reviewer_id,
        checks=tuple(checks),
        decided_at=datetime.now(UTC).isoformat(),
        correction_of=correction_of.strip(),
    )


def decision_is_accept(decision: ItemReviewDecision) -> bool:
    """An item passes review only when EVERY check is accepted."""
    return all(check.verdict == "accept" for check in decision.checks)


# ---------------------------------------------------------------------------
# §3.3 append-only review log (OUTSIDE the public repository)
# ---------------------------------------------------------------------------
def ensure_confidential_path(path: Path) -> Path:
    """Refuse any review-log path inside the public repository tree.

    Protocol §4: confidential evaluation content (items, answer keys,
    review decisions with reasons) lives OUTSIDE the public repository.
    This guard fails closed for paths under a directory containing a
    ``.git`` with a GitHub 'origin' remote (the public repo clone), so
    confidential content can never be written there by accident.
    """
    resolved = Path(path).resolve()
    probe = resolved
    for _ in range(32):
        git_dir = probe / ".git"
        if git_dir.exists():
            remote = _origin_remote(git_dir)
            if remote and "github.com" in remote:
                raise ReviewWorkflowError(
                    f"refusing confidential review log inside the public "
                    f"repository tree: {resolved}"
                )
        if probe.parent == probe:
            break
        probe = probe.parent
    return resolved


def _origin_remote(git_dir: Path) -> str:
    try:
        for line in (git_dir / "config").read_text().splitlines():
            if "url = " in line and "url" in line:
                return line.split("url = ", 1)[1].strip()
    except OSError:
        return ""
    return ""


class ReviewLog:
    """Append-only JSONL review log (protocol §3.3).

    Entries are only ever APPENDED; corrections are new entries that
    reference the entry they correct (``correction_of``), never edits.
    """

    def __init__(self, path: Path) -> None:
        self._path = ensure_confidential_path(path)
        if not self._path.exists():
            self._path.parent.mkdir(parents=True, exist_ok=True)
            self._path.write_text("")

    def append(self, decision: ItemReviewDecision) -> None:
        if decision.language != language_for(decision.language).code:  # type: ignore[union-attr]
            raise ReviewWorkflowError("decision language is not a known language")
        with self._path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(decision.to_dict(), ensure_ascii=False) + "\n")

    def entries(self) -> list[ItemReviewDecision]:
        decisions: list[ItemReviewDecision] = []
        for line in self._path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            payload = json.loads(line)
            checks = tuple(
                ReviewCheck(
                    task=str(c["task"]),
                    verdict=str(c["verdict"]),
                    reason=str(c["reason"]),
                )
                for c in payload.get("checks", [])
            )
            decisions.append(
                ItemReviewDecision(
                    item_id=str(payload["item_id"]),
                    language=str(payload["language"]),
                    reviewer_id=str(payload["reviewer_id"]),
                    checks=checks,
                    decided_at=str(payload.get("decided_at", "")),
                    correction_of=str(payload.get("correction_of", "")),
                )
            )
        return decisions

    def stats(self) -> dict[str, object]:
        """Aggregate statistics ONLY (protocol §4-safe)."""
        rows = self.entries()
        by_language: dict[str, dict[str, float]] = {}
        for row in rows:
            bucket = by_language.setdefault(
                row.language, {"decisions": 0.0, "accepted": 0.0}
            )
            bucket["decisions"] += 1
            if decision_is_accept(row):
                bucket["accepted"] += 1
        for bucket in by_language.values():
            bucket["acceptance_rate"] = (
                round(bucket["accepted"] / bucket["decisions"], 4)
                if bucket["decisions"]
                else 0.0
            )
        return {"entries": len(rows), "per_language": by_language}


def reviewer_agreement(
    decisions: list[ItemReviewDecision],
) -> dict[str, dict[str, object]]:
    """Two-reviewer agreement per item (protocol §3.2 resolution gate).

    Items with fewer than two distinct reviewers are reported as
    ``insufficient_reviewers``; disagreements (mixed accept verdicts)
    are reported as needing third-reviewer resolution.
    """
    by_item: dict[str, list[ItemReviewDecision]] = {}
    for decision in decisions:
        by_item.setdefault(decision.item_id, []).append(decision)
    report: dict[str, dict[str, object]] = {}
    for item_id, rows in by_item.items():
        reviewers = {row.reviewer_id for row in rows}
        if len(reviewers) < 2:
            report[item_id] = {
                "reviewers": len(reviewers),
                "status": "insufficient_reviewers",
            }
            continue
        accepted = [decision_is_accept(row) for row in rows]
        status = (
            "agreed-accepted"
            if all(accepted)
            else "agreed-rejected"
            if not any(accepted)
            else "disagreement-needs-third-reviewer"
        )
        report[item_id] = {"reviewers": len(reviewers), "status": status}
    return report


# ---------------------------------------------------------------------------
# §5 corpus item construction with rights gates
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class CorpusItemSpec:
    """One evaluation dataset item (skeleton; content stays confidential)."""

    item_id: str
    language: str
    category: str
    difficulty: str
    origin: str
    reviewer_id: str
    reviewed_at: str
    source_url: str = ""
    source_publisher: str = ""
    source_license: str = ""
    source_artifact_sha256: str = ""
    approved_uses: tuple[str, ...] = ()

    def to_public_dict(self) -> dict[str, object]:
        """Aggregate-safe projection: metadata only, never content."""
        return {
            "item_id": self.item_id,
            "language": self.language,
            "category": self.category,
            "difficulty": self.difficulty,
            "origin": self.origin,
            "rights_verified": bool(self.approved_uses),
        }


def build_corpus_item(
    *,
    item_id: str,
    language: str,
    category: str,
    difficulty: str,
    origin: str,
    reviewer_id: str,
    reviewed_at: str,
    source_url: str = "",
    source_publisher: str = "",
    source_license: str = "",
    source_artifact_sha256: str = "",
    approved_uses: tuple[str, ...] = (),
) -> CorpusItemSpec:
    """Validate + construct one corpus item under the §5 rules."""
    spec = language_for(language)
    if spec is None:
        raise ReviewWorkflowError(f"unknown language code: {language!r}")
    if not _item_id_re.match(item_id):
        raise ReviewWorkflowError(
            f"item id {item_id!r} must be '<lang>-<category>-<n>' for "
            f"language {spec.code!r}"
        )
    if not item_id.startswith(f"{spec.code}-"):
        raise ReviewWorkflowError(
            f"item id {item_id!r} language prefix does not match {spec.code!r}"
        )
    if category not in COVERAGE_CATEGORIES:
        raise ReviewWorkflowError(
            f"category {category!r} is not one of {COVERAGE_CATEGORIES}"
        )
    if difficulty not in DIFFICULTY_LABELS:
        raise ReviewWorkflowError(
            f"difficulty {difficulty!r} is not one of {DIFFICULTY_LABELS}"
        )
    if origin not in (
        ORIGIN_NATIVE_REVIEWED,
        ORIGIN_ENGINEERING,
        ORIGIN_SYNTHETIC,
    ):
        raise ReviewWorkflowError(f"unknown origin {origin!r}")
    if origin == ORIGIN_NATIVE_REVIEWED and not reviewer_id.strip():
        raise ReviewWorkflowError(
            "native-speaker-reviewed items require the reviewer identity"
        )
    if origin == ORIGIN_NATIVE_REVIEWED and not reviewed_at.strip():
        raise ReviewWorkflowError("native-speaker-reviewed items require a date")
    if origin in (ORIGIN_ENGINEERING, ORIGIN_SYNTHETIC):
        # Fixtures/synthetic items carry NO capability claim path and are
        # labelled as such; they also may not fake provenance.
        if source_url or source_license:
            raise ReviewWorkflowError(
                "engineering fixtures and synthetic items must not claim "
                "external-source provenance"
            )
    if origin == ORIGIN_NATIVE_REVIEWED and (source_url or source_publisher):
        # Non-original items carry the full rights block (protocol §2).
        if not (source_url and source_publisher and source_license):
            raise ReviewWorkflowError(
                "sourced items require url, publisher AND license in the "
                "rights block"
            )
        if not re.fullmatch(r"[0-9a-f]{64}", source_artifact_sha256):
            raise ReviewWorkflowError(
                "sourced items require the sha256 of the exact artifact"
            )
    return CorpusItemSpec(
        item_id=item_id,
        language=spec.code,
        category=category,
        difficulty=difficulty,
        origin=origin,
        reviewer_id=reviewer_id,
        reviewed_at=reviewed_at,
        source_url=source_url,
        source_publisher=source_publisher,
        source_license=source_license,
        source_artifact_sha256=source_artifact_sha256,
        approved_uses=tuple(approved_uses),
    )


def item_is_scoreable(item: CorpusItemSpec) -> bool:
    """The rights gate: only verified-origin items may be scored."""
    if item.origin == ORIGIN_NATIVE_REVIEWED:
        return bool(item.approved_uses)
    return False


# ---------------------------------------------------------------------------
# Per-language evaluation workflow status + genuine blockers
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class LanguageBlocker:
    """A recorded, genuine blocker (protocol §6 honest status)."""

    language: str
    blocker: str
    detail: str

    def to_dict(self) -> dict[str, str]:
        return {
            "language": self.language,
            "blocker": self.blocker,
            "detail": self.detail,
        }


@dataclass
class LanguageWorkflowStatus:
    """The complete honest workflow status for one language."""

    language: str
    display_name: str
    engineering_surfaces: dict[str, str] = field(default_factory=dict)
    native_reviewed_items: int = 0
    reviewer_count: int = 0
    scoreable_items: int = 0
    blockers: list[LanguageBlocker] = field(default_factory=list)

    def to_dict(self) -> dict[str, object]:
        return {
            "language": self.language,
            "display_name": self.display_name,
            "engineering_surfaces": dict(self.engineering_surfaces),
            "native_reviewed_items": self.native_reviewed_items,
            "reviewer_count": self.reviewer_count,
            "scoreable_items": self.scoreable_items,
            "blockers": [b.to_dict() for b in self.blockers],
            "capability_claimed": False,
        }


def workflow_status_for_language(
    spec: LanguageSpec,
    *,
    reviewers: list[ReviewerProfile] | None = None,
    items: list[CorpusItemSpec] | None = None,
    decisions: list[ItemReviewDecision] | None = None,
) -> LanguageWorkflowStatus:
    """Assemble the honest per-language evaluation workflow status.

    Distinguishes ENGINEERING fixtures (pipeline smoke tests only, never a
    capability claim) from NATIVE-SPEAKER-REVIEWED evaluations, and records
    the GENUINE blockers that keep each language unevaluated today.
    """
    reviewers = [r for r in (reviewers or []) if r.language == spec.code]
    items = [i for i in (items or []) if i.language == spec.code]
    decisions = [d for d in (decisions or []) if d.language == spec.code]
    native_items = [i for i in items if i.origin == ORIGIN_NATIVE_REVIEWED]
    engineering = [i for i in items if i.origin == ORIGIN_ENGINEERING]
    synthetic = [i for i in items if i.origin == ORIGIN_SYNTHETIC]

    status = LanguageWorkflowStatus(
        language=spec.code,
        display_name=spec.name,
        engineering_surfaces={
            "engineering_fixture_items": str(len(engineering)),
            "synthetic_pipeline_items": str(len(synthetic)),
            "courtesy_translation_references": (
                "engineer-authored (pipeline smoke tests only)"
            ),
        },
        native_reviewed_items=len(native_items),
        reviewer_count=len(reviewers),
        scoreable_items=sum(1 for i in native_items if item_is_scoreable(i)),
    )

    # Genuine blockers, recorded as data (protocol §6 honest status).
    if not reviewers:
        status.blockers.append(
            LanguageBlocker(
                language=spec.code,
                blocker="reviewer-panel-not-recruited",
                detail=(
                    "No native-speaker reviewer is registered for "
                    f"{spec.name}; recruitment, consent and paid "
                    "compensation (protocol §3.1) have not taken place."
                ),
            )
        )
    if not items:
        status.blockers.append(
            LanguageBlocker(
                language=spec.code,
                blocker="no-evaluation-items",
                detail=(
                    "No evaluation items exist for this language yet "
                    "(protocol §5 coverage categories are unpopulated)."
                ),
            )
        )
    elif not native_items:
        status.blockers.append(
            LanguageBlocker(
                language=spec.code,
                blocker="no-native-reviewed-items",
                detail=(
                    "Items exist but none are native-speaker-reviewed; "
                    "engineering fixtures and synthetic items can never "
                    "yield a capability claim."
                ),
            )
        )
    unscoreable = [i for i in native_items if not item_is_scoreable(i)]
    if native_items and unscoreable:
        status.blockers.append(
            LanguageBlocker(
                language=spec.code,
                blocker="rights-not-verified",
                detail=(
                    f"{len(unscoreable)} native-reviewed items have empty "
                    "approved_uses (unverified rights); the registry "
                    "refuses to score them."
                ),
            )
        )
    unresolved = [
        item_id
        for item_id, report in reviewer_agreement(decisions).items()
        if str(report.get("status")) == "disagreement-needs-third-reviewer"
    ]
    if unresolved:
        status.blockers.append(
            LanguageBlocker(
                language=spec.code,
                blocker="review-disagreements-unresolved",
                detail=(
                    f"{len(unresolved)} items have unresolved two-reviewer "
                    "disagreements awaiting third-reviewer resolution."
                ),
            )
        )
    return status


__all__ = [
    "COVERAGE_CATEGORIES",
    "DIFFICULTY_LABELS",
    "ORIGIN_ENGINEERING",
    "ORIGIN_NATIVE_REVIEWED",
    "ORIGIN_SYNTHETIC",
    "PRIORITY_LANGUAGES",
    "REVIEW_TASKS",
    "VERDICTS",
    "LanguageBlocker",
    "LanguageWorkflowStatus",
    "ReviewCheck",
    "ReviewLog",
    "ReviewWorkflowError",
    "ReviewerProfile",
    "build_corpus_item",
    "decision_is_accept",
    "ensure_confidential_path",
    "item_is_scoreable",
    "record_item_decision",
    "register_reviewer",
    "reviewer_agreement",
    "workflow_status_for_language",
]
