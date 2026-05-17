"""Skeleton tests for Group B+D+F tools (stubs that still raise NotImplementedError).

UC-10 SlotRecommender behavior tests -> tests/domain/tools/test_slot_recommender.py
UC-14 EnrollmentSimulator behavior tests -> tests/domain/tools/test_enrollment_simulator.py

UC-9 historical-offering prediction is owned by FuturePlanner +
apps.planner.views (which reads ``CourseOffering`` directly), so the
old ``HistoryAnalyzer`` stub was removed.
"""
from domain.tools.enrollment_simulator import EnrollmentReport


def test_enrollment_report_dataclass_shape() -> None:
    rep = EnrollmentReport(course_code="CSIE2030", probability=0.62, sample_size=120)
    assert rep.probability == 0.62
