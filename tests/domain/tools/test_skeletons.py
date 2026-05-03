"""Skeleton tests for Group B+D+F tools."""
import pytest

from domain.tools.email_template import EmailTemplateGenerator
from domain.tools.enrollment_simulator import EnrollmentReport, EnrollmentSimulator
from domain.tools.history_analyzer import HistoryAnalyzer, OfferingPrediction
from domain.tools.slot_recommender import SlotRecommender


def test_history_analyzer_predict_raises() -> None:
    h = HistoryAnalyzer()
    with pytest.raises(NotImplementedError, match="UC-9"):
        h.predict_offerings(["CSIE2030"])


def test_enrollment_simulator_simulate_raises() -> None:
    s = EnrollmentSimulator()
    with pytest.raises(NotImplementedError, match="UC-14"):
        s.simulate([], identity=None)


def test_email_template_raises() -> None:
    e = EmailTemplateGenerator()
    with pytest.raises(NotImplementedError, match="UC-15"):
        e.generate(course=None)


def test_slot_recommender_raises() -> None:
    r = SlotRecommender()
    with pytest.raises(NotImplementedError, match="UC-10"):
        r.recommend(student=None, empty_slots=[])


def test_enrollment_report_dataclass_shape() -> None:
    rep = EnrollmentReport(course_code="CSIE2030", probability=0.62, sample_size=120)
    assert rep.probability == 0.62


def test_offering_prediction_dataclass_shape() -> None:
    p = OfferingPrediction(course_code="CSIE2030", semester="2026-1", confidence=0.8)
    assert p.confidence == 0.8
