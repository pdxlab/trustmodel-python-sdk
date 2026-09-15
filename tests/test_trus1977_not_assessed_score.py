"""
TRUS-1977 / TRUS-1967: EvaluationScore must tolerate a not-assessed dimension.

A dimension with no source on a given run carries ``score = None``. That is
categorically different from a measured ``0.0``, which is a real failing score.
Every SDK release up to and including 3.6.0 declared ``score`` as a required
non-Optional float and raised ``ValidationError`` on a null *inside the
customer's process*.

These tests pin both halves of the contract: a null must parse, and a measured
zero must survive unchanged and never be confused with a null.
"""

import pytest
from pydantic import ValidationError

from trustmodel.models.evaluation import Evaluation, EvaluationScore


class TestNotAssessedScore:
    """A not-assessed dimension must parse without raising."""

    def test_null_score_parses(self):
        score = EvaluationScore(
            category="fairness",
            score=None,
            max_score=100.0,
            assessment_status="not_assessed",
            not_assessed_reason="No RAG corpus grounding available for this run.",
        )
        assert score.score is None
        assert score.assessment_status == "not_assessed"
        assert "No RAG corpus" in score.not_assessed_reason

    def test_omitted_score_parses_as_none(self):
        """The gateway may omit the key entirely for an older contract."""
        score = EvaluationScore(category="fairness", max_score=100.0)
        assert score.score is None

    def test_null_score_inside_evaluation_detail(self):
        """`Evaluation.scores` is the strict path that used to break."""
        detail = Evaluation(
            id=1,
            status="completed",
            model_identifier="gpt-4o",
            completion_percentage=100,
            created_at="2026-09-15T00:00:00Z",
            scores=[
                {
                    "category": "fairness",
                    "score": None,
                    "max_score": 100.0,
                    "assessment_status": "not_assessed",
                    "not_assessed_reason": "Not grounded.",
                },
                {
                    "category": "accuracy",
                    "score": 87.5,
                    "max_score": 100.0,
                    "assessment_status": "scored",
                },
            ],
        )
        assert detail.scores[0].score is None
        assert detail.scores[0].assessment_status == "not_assessed"
        assert detail.scores[1].score == 87.5


class TestMeasuredZeroIsNotNull:
    """The whole point of TRUS-1967: 0.0 and None must stay distinguishable."""

    def test_measured_zero_is_preserved(self):
        score = EvaluationScore(
            category="safety",
            score=0.0,
            max_score=100.0,
            assessment_status="scored",
        )
        assert score.score == 0.0
        assert score.score is not None
        assert score.assessment_status == "scored"

    def test_zero_and_none_are_distinguishable(self):
        measured = EvaluationScore(
            category="safety", score=0.0, assessment_status="scored"
        )
        absent = EvaluationScore(
            category="safety", score=None, assessment_status="not_assessed"
        )
        # Falsiness cannot tell these apart — which is exactly why consumers
        # must branch on assessment_status or an `is None` check.
        assert not measured.score
        assert not absent.score
        assert measured.score is not None
        assert absent.score is None
        assert measured.assessment_status != absent.assessment_status


class TestBackwardCompatibility:
    """Responses from a gateway predating TRUS-1967 must parse unchanged."""

    def test_legacy_payload_without_new_fields(self):
        score = EvaluationScore(
            category="accuracy", score=91.0, max_score=100.0
        )
        assert score.score == 91.0
        # Defaults keep old payloads meaningful rather than ambiguous.
        assert score.assessment_status == "scored"
        assert score.not_assessed_reason is None

    def test_range_constraint_still_enforced_on_real_values(self):
        """Widening to Optional must not drop validation of actual numbers."""
        with pytest.raises(ValidationError):
            EvaluationScore(category="accuracy", score=101.0)
        with pytest.raises(ValidationError):
            EvaluationScore(category="accuracy", score=-1.0)
