from apps.core.models import StudentRecord
from apps.graduation.models import (
    CourseOfferingRecord,
    GraduationRequirementRecord,
    RequirementCourseRecord,
    RequirementRuleRecord,
    StudentCompletedCourseRecord,
    StudentCreditBucketRecord,
    StudentIdentityRecord,
    StudentPlannedCourseRecord,
)
from domain.graduation.feasibility import GraduationPlan, RequiredCoursePlan
from domain.graduation.identity_profile import (
    DoubleMajor,
    IdentityProfile,
    Major,
    Minor,
    Program,
)
from domain.graduation.rule_node import CreditRule, RuleGroup
from domain.graduation.tracker import SimpleGraduationTracker
from domain.planner.timetable_version import TimetableVersion


def rule_record_to_domain(record: RequirementRuleRecord) -> CreditRule:
    return CreditRule(
        name=record.name,
        code_prefix=record.code_prefix,
        required_credits=record.min_credits,
    )

def requirement_record_to_identity(record: GraduationRequirementRecord):
    rule_group = RuleGroup(
        name=record.name,
        children=[
            rule_record_to_domain(rule)
            for rule in record.rules.all()
        ],
    )

    identity_cls = {
        GraduationRequirementRecord.IdentityType.MAJOR: Major,
        GraduationRequirementRecord.IdentityType.DOUBLE_MAJOR: DoubleMajor,
        GraduationRequirementRecord.IdentityType.MINOR: Minor,
        GraduationRequirementRecord.IdentityType.PROGRAM: Program,
    }[record.identity_type]

    return identity_cls(
        name=record.name,
        rules=rule_group,
    )

def load_student_identities(student: StudentRecord) -> tuple[IdentityProfile, ...]:
    records = (
        StudentIdentityRecord.objects
        .filter(student=student)
        .select_related("requirement")
        .prefetch_related("requirement__rules")
    )

    return tuple(
        requirement_record_to_identity(record.requirement)
        for record in records
    )


def load_student_taken_credits(student: StudentRecord) -> dict[str, int]:
    return {
        record.code_prefix: record.earned_credits
        for record in StudentCreditBucketRecord.objects.filter(student=student)
    }


def build_graduation_plan(
    student: StudentRecord,
    target_semester: str,
) -> GraduationPlan:
    identity_requirements = (
        StudentIdentityRecord.objects
        .filter(student=student)
        .values_list("requirement_id", flat=True)
    )
    required_course_links = (
        RequirementCourseRecord.objects
        .filter(rule__requirement_id__in=identity_requirements, is_required=True)
        .select_related("course", "rule__requirement")
    )

    required_courses = tuple(
        RequiredCoursePlan(
            code=link.course.code,
            name=link.course.name,
            identity_name=link.rule.requirement.name,
            prereq_codes=tuple(link.course.prereq_codes),
        )
        for link in required_course_links
    )
    required_course_codes = {course.code for course in required_courses}
    taken_credits = load_student_taken_credits(student)
    deficit_report = SimpleGraduationTracker(
        identities=load_student_identities(student),
        taken_credits=taken_credits,
    ).evaluate(TimetableVersion(version_id="feasibility", course_codes=()))

    completed_course_codes = tuple(
        StudentCompletedCourseRecord.objects
        .filter(student=student)
        .values_list("course__code", flat=True)
    )
    planned_course_semesters = {
        record.course.code: record.planned_semester
        for record in (
            StudentPlannedCourseRecord.objects
            .filter(student=student)
            .select_related("course")
        )
    }
    offering_semesters: dict[str, list[str]] = {}
    for record in (
        CourseOfferingRecord.objects
        .filter(course__code__in=required_course_codes)
        .select_related("course")
    ):
        offering_semesters.setdefault(record.course.code, []).append(record.semester)

    return GraduationPlan(
        target_semester=target_semester,
        completed_course_codes=completed_course_codes,
        planned_course_semesters=planned_course_semesters,
        required_courses=required_courses,
        course_offering_semesters={
            code: tuple(sorted(semesters))
            for code, semesters in offering_semesters.items()
        },
        identity_credit_deficits=deficit_report.per_identity,
    )


def build_feasibility_timeline(student: StudentRecord) -> list[dict]:
    timeline: dict[str, dict] = {}

    for record in (
        StudentCompletedCourseRecord.objects
        .filter(student=student)
        .select_related("course")
    ):
        term = timeline.setdefault(record.semester, {
            "semester": record.semester,
            "state": "done",
            "courses": [],
        })
        term["courses"].append({
            "code": record.course.code,
            "name": record.course.name,
            "state": "done",
        })

    for record in (
        StudentPlannedCourseRecord.objects
        .filter(student=student)
        .select_related("course")
    ):
        term = timeline.setdefault(record.planned_semester, {
            "semester": record.planned_semester,
            "state": "future",
            "courses": [],
        })
        if term["state"] != "done":
            term["state"] = "future"
        term["courses"].append({
            "code": record.course.code,
            "name": record.course.name,
            "state": "plan",
        })

    return [
        timeline[semester]
        for semester in sorted(timeline, key=_semester_sort_key)
    ]


def _semester_sort_key(semester: str) -> tuple[int, int]:
    year, term = semester.split("-", maxsplit=1)
    return int(year), int(term)
