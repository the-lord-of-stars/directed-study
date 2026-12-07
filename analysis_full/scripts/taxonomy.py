"""Single canonical source of truth for controlled-vocabulary taxonomies.

All enums are loaded directly from the frozen schema files under
schemas/*.json -- those files ARE the source of truth (they're what
jsonschema.validate ultimately checks against for the general pipeline);
this module just exposes them as Python sets/lists so every caller
(structured-output schema builders, normalization, tests, audit scripts)
reads the exact same values instead of maintaining a second copy that can
drift out of sync.

Alias maps (for explicitly-approved, evidence-checked normalization of
near-miss model output) are the one thing genuinely owned here, since they
are pipeline-normalization policy, not part of the frozen record schema.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

SCHEMA_DIR = Path(__file__).resolve().parents[1] / "schemas"

_phase_schema = json.loads((SCHEMA_DIR / "phase_record.schema.json").read_text())

VALID_BOUNDARY_EVENTS: frozenset[str] = frozenset(_phase_schema["properties"]["boundary_event"]["enum"])
VALID_TASK_PHASE_FAMILIES: frozenset[str] = frozenset(
    v for v in _phase_schema["properties"]["task_phase_family"]["enum"] if v is not None
)
VALID_MODES: tuple[str, ...] = ("L1", "L2", "L3", "L4", "L5", "Insufficient evidence")
VALID_CONFIDENCE: tuple[str, ...] = ("High", "Medium", "Low", "Insufficient evidence")

# Human-readable task_phase text deterministically derived from
# task_phase_family (see run_sonnet_shard.py._derive_task_phase). Every
# VALID_TASK_PHASE_FAMILIES key must appear here.
TASK_PHASE_FAMILY_DISPLAY: dict[str, str] = {
    "requirements_clarification": "Requirements clarification",
    "planning_design": "Planning and design",
    "environment_setup": "Environment and workspace setup",
    "implementation": "Implementation",
    "artifact_generation": "Artifact generation",
    "testing_verification": "Testing and verification",
    "debugging_remediation": "Debugging and remediation",
    "external_review_ci_response": "External review / CI response",
    "joint_deliberation": "Joint deliberation",
    "approval_authorization": "Approval and authorization",
    "commit_push_pr_deployment": "Commit, push, PR, or deployment",
    "documentation": "Documentation",
    "handoff_takeover": "Handoff or takeover",
    "completion_wrapup": "Completion and wrap-up",
}
assert set(TASK_PHASE_FAMILY_DISPLAY) == VALID_TASK_PHASE_FAMILIES, (
    "TASK_PHASE_FAMILY_DISPLAY must cover exactly VALID_TASK_PHASE_FAMILIES"
)

# Explicitly-approved aliases only (see run_sonnet_shard.py section 1 fix):
# a human_interventions-taxonomy word Sonnet sometimes reaches for instead
# of the boundary_event taxonomy, mapped ONLY where the target is
# unambiguous on its own. "failure_report" and "correction" are NOT here --
# they require evidence-aware disambiguation (see
# run_sonnet_shard.py:_normalize_boundary_event) and must never be silently
# force-mapped to "other".
BOUNDARY_EVENT_UNAMBIGUOUS_ALIASES: dict[str, str] = {
    "clarification": "requirement_clarification",
    "preference_expression": "preference_feedback",
    "expert_contribution": "expert_feedback",
    "veto": "rejection",
    "process_control": "task_progression",
    "external_evidence": "external_information_handoff",
    "delegation": "delegation_to_agent",
}

# Ambiguous aliases requiring evidence-aware disambiguation. Each entry maps
# to a list of (keyword_pattern, canonical_value) tried in order against the
# phase's rationale/evidence text; if none match, normalization FAILS
# (raises TaxonomyValidationError) rather than guessing or defaulting to
# "other" -- see _normalize_boundary_event.
AMBIGUOUS_BOUNDARY_EVENT_ALIASES: dict[str, list[tuple[str, str]]] = {
    "failure_report": [
        (r"\b(pytest|jest|go test|cargo test|npm test|unit test|test suite|test case|assert(ion)?s?)\b", "test_failure"),
        (r"\b(ci|github actions|workflow run|pipeline|continuous integration)\b", "ci_failure"),
        (r"\b(runtime error|production|crash(ed)?|user report|external|api (call )?fail|deployed)\b", "external_failure"),
    ],
    "correction": [
        (r"\b(requirement|spec(ification)?|scope|requested behavior|what (was|is) asked|changed (the |)mind)\b", "requirement_correction"),
        (r"\b(implementation|bug|code|logic|result|output|wrong (value|behavior)|fix(ed)?)\b", "implementation_correction"),
    ],
}


class TaxonomyValidationError(ValueError):
    """Raised when a boundary_event value is not a canonical value, not an
    unambiguous alias, and not resolvable from evidence text -- caller must
    fail validation and preserve the raw output for review rather than
    guess or default to 'other'."""

    def __init__(self, raw_value: str, reason: str):
        self.raw_value = raw_value
        self.reason = reason
        super().__init__(f"boundary_event {raw_value!r} could not be normalized: {reason}")


def normalize_boundary_event(raw_value: str | None, evidence_text: str = "") -> tuple[str, str | None]:
    """Returns (normalized_value, raw_value_if_it_differed_else_None).

    Never silently maps an unknown value to "other". Only three outcomes:
      1. raw_value is already canonical -> returned unchanged, raw=None.
      2. raw_value is an approved unambiguous alias -> mapped, raw preserved.
      3. raw_value is an approved ambiguous alias AND evidence_text contains
         a disambiguating keyword pattern -> mapped, raw preserved.
      4. anything else (unknown value, or an ambiguous alias with no
         matching keyword pattern) -> raises TaxonomyValidationError;
         caller must fail validation, not guess.
    Does not make any model call -- disambiguation uses only the evidence
    text already produced by the same annotation call (the phase's own
    rationale), never a fresh Sonnet request.
    """
    if raw_value in VALID_BOUNDARY_EVENTS:
        return raw_value, None

    key = str(raw_value or "").strip().lower().replace("-", "_").replace(" ", "_")

    if key in BOUNDARY_EVENT_UNAMBIGUOUS_ALIASES:
        return BOUNDARY_EVENT_UNAMBIGUOUS_ALIASES[key], raw_value

    if key in AMBIGUOUS_BOUNDARY_EVENT_ALIASES:
        text = evidence_text or ""
        for pattern, target in AMBIGUOUS_BOUNDARY_EVENT_ALIASES[key]:
            if re.search(pattern, text, re.IGNORECASE):
                return target, raw_value
        raise TaxonomyValidationError(
            raw_value,
            f"'{key}' is a recognized ambiguous alias but no disambiguating keyword pattern "
            f"matched the phase rationale/evidence text -- cannot resolve without guessing.",
        )

    raise TaxonomyValidationError(raw_value, "not a canonical value and not a recognized alias")
