from apps.core.models import StudentCourseEnrollmentRecord, StudentRecord
from apps.graduation.models import (
    CourseOfferingRecord,
    GraduationRequirementRecord,
    RequirementCourseRecord,
    RequirementRuleRecord,
    StudentCreditBucketRecord,
    StudentIdentityRecord,
)
from domain.graduation.feasibility import (
    GraduationPlan,
    RequiredCoursePlan,
    semester_key,
)
from domain.graduation.identity_profile import (
    DoubleMajor,
    IdentityProfile,
    Major,
    Minor,
    Program,
)
from domain.graduation.program_recommender import (
    ProgramCourseRequirement,
    ProgramRecommendation,
    ProgramRecommender,
    ProgramRequirement,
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

def requirement_record_to_identity(
    record: GraduationRequirementRecord,
) -> IdentityProfile:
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
    # Unsaved (Visitor) student has no PK and therefore no related rows.
    if not student.pk:
        return ()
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
    if not student.pk:
        return {}
    return {
        record.code_prefix: record.earned_credits
        for record in StudentCreditBucketRecord.objects.filter(student=student)
    }


def required_course_codes_for_student(student: StudentRecord) -> frozenset[str]:
    """Course codes that are *required* by any identity the student holds.

    Drives UC-14's 身分優先序 (identity-priority) enrollment model: NTNU
    gives a student earlier-round enrollment priority for courses that
    are required by their major / double-major / minor / program, so the
    simulator boosts the admission probability for these codes.

    Returns an empty set for an unsaved (Visitor) student or one with no
    joined identities.
    """
    if not student.pk:
        return frozenset()
    identity_requirements = (
        StudentIdentityRecord.objects
        .filter(student=student)
        .values_list("requirement_id", flat=True)
    )
    codes = (
        RequirementCourseRecord.objects
        .filter(rule__requirement_id__in=identity_requirements, is_required=True)
        .values_list("course__code", flat=True)
    )
    return frozenset(codes)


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
        StudentCourseEnrollmentRecord.objects
        .filter(student=student, status=StudentCourseEnrollmentRecord.Status.COMPLETED)
        .values_list("course__code", flat=True)
    )
    planned_course_semesters = {
        record.course.code: record.semester
        for record in (
            StudentCourseEnrollmentRecord.objects
            .filter(student=student, status=StudentCourseEnrollmentRecord.Status.PLANNED)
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
        StudentCourseEnrollmentRecord.objects
        .filter(student=student)
        .exclude(status=StudentCourseEnrollmentRecord.Status.DROPPED)
        .select_related("course")
    ):
        is_done = record.status == StudentCourseEnrollmentRecord.Status.COMPLETED
        term = timeline.setdefault(record.semester, {
            "semester": record.semester,
            "state": "done" if is_done else "future",
            "courses": [],
        })
        if not is_done and term["state"] != "done":
            term["state"] = "future"
        term["courses"].append({
            "code": record.course.code,
            "name": record.course.name,
            "state": "done" if is_done else "plan",
        })
    return [
        timeline[semester]
        for semester in sorted(timeline, key=semester_key)
    ]


def load_program_requirements(student: StudentRecord) -> tuple[ProgramRequirement, ...]:
    if not student.pk:
        joined_requirement_ids: set[int] = set()
    else:
        joined_requirement_ids = set(
            StudentIdentityRecord.objects
            .filter(
                student=student,
                requirement__identity_type=GraduationRequirementRecord.IdentityType.PROGRAM,
            )
            .values_list("requirement_id", flat=True)
        )
    program_records = (
        GraduationRequirementRecord.objects
        .filter(identity_type=GraduationRequirementRecord.IdentityType.PROGRAM)
        .prefetch_related(
            "rules__course_requirements__course",
            "rules__course_requirements__course__graduation_offerings",
        )
        .order_by("name", "code")
    )

    return tuple(
        ProgramRequirement(
            code=program.code,
            name=program.name,
            required_credits=program.total_required_credits,
            required_courses=tuple(
                ProgramCourseRequirement(
                    code=link.course.code,
                    name=link.course.name,
                    credits=link.course.credits,
                    offering_semesters=tuple(
                        sorted(
                            offering.semester
                            for offering in link.course.graduation_offerings.all()
                        )
                    ),
                )
                for rule in program.rules.all()
                for link in rule.course_requirements.all()
                if link.is_required
            ),
            is_joined=program.id in joined_requirement_ids,
        )
        for program in program_records
    )


def load_student_completed_and_planned_course_codes(
    student: StudentRecord,
) -> tuple[tuple[str, ...], tuple[str, ...]]:
    if not student.pk:
        return (), ()
    enrollments = (
        StudentCourseEnrollmentRecord.objects
        .filter(
            student=student,
            status__in=(
                StudentCourseEnrollmentRecord.Status.COMPLETED,
                StudentCourseEnrollmentRecord.Status.PLANNED,
                StudentCourseEnrollmentRecord.Status.ENROLLED,
            ),
        )
        .select_related("course")
    )

    completed_course_codes = []
    planned_course_codes = []
    for enrollment in enrollments:
        if enrollment.status == StudentCourseEnrollmentRecord.Status.COMPLETED:
            completed_course_codes.append(enrollment.course.code)
        else:
            planned_course_codes.append(enrollment.course.code)

    return tuple(completed_course_codes), tuple(planned_course_codes)


def recommend_programs_for_student(
    student: StudentRecord,
    *,
    min_missing_courses: int = 1,
    max_missing_courses: int = 3,
) -> tuple[ProgramRecommendation, ...]:
    (
        completed_course_codes,
        planned_course_codes,
    ) = load_student_completed_and_planned_course_codes(student)
    return ProgramRecommender(
        min_missing_courses=min_missing_courses,
        max_missing_courses=max_missing_courses,
    ).recommend(
        programs=load_program_requirements(student),
        completed_course_codes=completed_course_codes,
        planned_course_codes=planned_course_codes,
    )
