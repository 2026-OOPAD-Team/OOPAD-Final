"""Behavior tests for EnrollmentSimulator (UC-14)."""
from domain.tools.enrollment_simulator import EnrollmentSimulator


def test_simulate_no_data_returns_zero_probability() -> None:
    sim = EnrollmentSimulator()
    reports = sim.simulate(["CSIE2030"], identity=None)
    assert len(reports) == 1
    assert reports[0].course_code == "CSIE2030"
    assert reports[0].probability == 0.0
    assert reports[0].sample_size == 0


def test_simulate_uses_historical_data() -> None:
    historical = {
        "CSIE2030": {"total_applicants": 100, "got_in_count": 60},
        "CSIE3210": {"total_applicants": 50, "got_in_count": 25},
    }
    sim = EnrollmentSimulator(historical_data=historical)
    reports = sim.simulate(["CSIE2030", "CSIE3210"], identity=None)
    assert len(reports) == 2
    assert reports[0].probability == 0.6
    assert reports[0].sample_size == 100
    assert reports[1].probability == 0.5
    assert reports[1].sample_size == 50


def test_simulate_zero_total_returns_zero_probability() -> None:
    historical = {"X": {"total_applicants": 0, "got_in_count": 0}}
    sim = EnrollmentSimulator(historical_data=historical)
    reports = sim.simulate(["X"], identity=None)
    assert reports[0].probability == 0.0
    assert reports[0].sample_size == 0


def test_simulate_returns_reports_in_input_order() -> None:
    historical = {
        "B": {"total_applicants": 100, "got_in_count": 50},
        "A": {"total_applicants": 100, "got_in_count": 90},
    }
    sim = EnrollmentSimulator(historical_data=historical)
    reports = sim.simulate(["A", "B"], identity=None)
    assert [r.course_code for r in reports] == ["A", "B"]


def test_simulate_missing_course_in_data_returns_zero() -> None:
    historical = {"CSIE2030": {"total_applicants": 80, "got_in_count": 40}}
    sim = EnrollmentSimulator(historical_data=historical)
    reports = sim.simulate(["CSIE9999"], identity=None)
    assert reports[0].course_code == "CSIE9999"
    assert reports[0].probability == 0.0
    assert reports[0].sample_size == 0


def test_simulate_empty_course_list_returns_empty() -> None:
    sim = EnrollmentSimulator()
    reports = sim.simulate([], identity=None)
    assert reports == []


def test_simulate_probability_rounded_correctly() -> None:
    historical = {"C": {"total_applicants": 3, "got_in_count": 1}}
    sim = EnrollmentSimulator(historical_data=historical)
    reports = sim.simulate(["C"], identity=None)
    assert abs(reports[0].probability - 1 / 3) < 1e-9
    assert reports[0].sample_size == 3


# ---------------------------------------------------------------------------
# 身分優先序 — identity-priority boost (UC-14 core mechanic).
# ---------------------------------------------------------------------------


def test_priority_course_gets_boosted_probability() -> None:
    """A course required by the student's identity is enrolled in an
    earlier round, so its admission chance is boosted toward 1.0."""
    historical = {"CSIE2030": {"total_applicants": 100, "got_in_count": 40}}
    sim = EnrollmentSimulator(historical_data=historical)
    base = sim.simulate(["CSIE2030"])[0].probability
    boosted = sim.simulate(
        ["CSIE2030"], priority_codes=frozenset({"CSIE2030"}),
    )[0].probability
    assert base == 0.4
    # p' = 0.4 + (1 - 0.4) * 0.5 = 0.7
    assert abs(boosted - 0.7) < 1e-9
    assert boosted > base


def test_non_priority_course_is_unchanged() -> None:
    historical = {"GE0001": {"total_applicants": 100, "got_in_count": 40}}
    sim = EnrollmentSimulator(historical_data=historical)
    reports = sim.simulate(["GE0001"], priority_codes=frozenset({"CSIE2030"}))
    assert reports[0].probability == 0.4


def test_priority_cannot_manufacture_a_sample() -> None:
    """A prioritised course with no historical data still reports 0.0 —
    priority can't conjure admission odds from nothing."""
    sim = EnrollmentSimulator()
    reports = sim.simulate(["CSIE2030"], priority_codes=frozenset({"CSIE2030"}))
    assert reports[0].probability == 0.0
    assert reports[0].sample_size == 0


def test_priority_boost_never_exceeds_one() -> None:
    historical = {"HOT": {"total_applicants": 100, "got_in_count": 90}}
    sim = EnrollmentSimulator(historical_data=historical)
    boosted = sim.simulate(["HOT"], priority_codes=frozenset({"HOT"}))[0].probability
    # 0.9 + (1 - 0.9) * 0.5 = 0.95, still <= 1.0
    assert boosted <= 1.0
    assert abs(boosted - 0.95) < 1e-9
