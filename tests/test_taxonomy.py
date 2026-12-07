"""Tests for analysis_full/scripts/taxonomy.py -- boundary_event/
task_phase_family normalization (production pipeline fix: enforce the
canonical enum at generation time AND at final validation, from one
canonical source of truth; never silently default an unmappable value to
'other')."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "analysis_full" / "scripts"))
import taxonomy as t  # noqa: E402


def test_every_canonical_boundary_event_passes_through_unchanged():
    for value in t.VALID_BOUNDARY_EVENTS:
        normalized, raw = t.normalize_boundary_event(value, evidence_text="")
        assert normalized == value
        assert raw is None  # no normalization occurred -> no raw_boundary_event recorded


def test_failure_report_test_context_maps_to_test_failure():
    normalized, raw = t.normalize_boundary_event("failure_report", "the pytest suite failed with 3 assertion errors")
    assert normalized == "test_failure"
    assert raw == "failure_report"  # raw value preserved for audit


def test_failure_report_ci_context_maps_to_ci_failure():
    normalized, raw = t.normalize_boundary_event("failure_report", "the GitHub Actions workflow run failed")
    assert normalized == "ci_failure"
    assert raw == "failure_report"


def test_failure_report_external_context_maps_to_external_failure():
    normalized, raw = t.normalize_boundary_event("failure_report", "user reported a runtime crash in production")
    assert normalized == "external_failure"
    assert raw == "failure_report"


def test_failure_report_without_disambiguating_evidence_fails_validation():
    with pytest.raises(t.TaxonomyValidationError) as exc_info:
        t.normalize_boundary_event("failure_report", "something went wrong")
    assert exc_info.value.raw_value == "failure_report"


def test_correction_requirement_context_maps_to_requirement_correction():
    normalized, raw = t.normalize_boundary_event("correction", "user corrected the requirement, scope was wrong")
    assert normalized == "requirement_correction"
    assert raw == "correction"


def test_correction_implementation_context_maps_to_implementation_correction():
    normalized, raw = t.normalize_boundary_event("correction", "the implementation had a bug that was fixed")
    assert normalized == "implementation_correction"
    assert raw == "correction"


def test_correction_without_disambiguating_evidence_fails_validation():
    with pytest.raises(t.TaxonomyValidationError):
        t.normalize_boundary_event("correction", "")


def test_unknown_value_fails_validation_not_silently_other():
    with pytest.raises(t.TaxonomyValidationError) as exc_info:
        t.normalize_boundary_event("some_made_up_category", "irrelevant text")
    assert exc_info.value.raw_value == "some_made_up_category"
    # must NOT silently resolve to "other"
    assert "other" not in str(exc_info.value).split("could not be normalized:")[0]


def test_unambiguous_alias_maps_without_needing_evidence_text():
    normalized, raw = t.normalize_boundary_event("clarification", evidence_text="")
    assert normalized == "requirement_clarification"
    assert raw == "clarification"


def test_normalization_never_makes_a_model_call(monkeypatch):
    """normalize_boundary_event must be pure Python -- verify no network/
    subprocess symbol is even importable from within the function's module
    (claude_cli is not imported by taxonomy.py)."""
    assert "claude_cli" not in dir(t)
    assert "subprocess" not in dir(t)


def test_task_phase_family_display_covers_every_canonical_family():
    assert set(t.TASK_PHASE_FAMILY_DISPLAY) == t.VALID_TASK_PHASE_FAMILIES
    for family, display in t.TASK_PHASE_FAMILY_DISPLAY.items():
        assert display and display[0].isupper()


def test_boundary_event_source_of_truth_matches_phase_schema():
    import json
    schema = json.loads((Path(__file__).resolve().parents[1] / "analysis_full" / "schemas"
                          / "phase_record.schema.json").read_text())
    assert t.VALID_BOUNDARY_EVENTS == frozenset(schema["properties"]["boundary_event"]["enum"])
