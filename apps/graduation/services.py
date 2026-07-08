from apps.core import semester as current_semester
from apps.core.models import (
    CourseOffering,
    StudentCourseEnrollmentRecord,
    StudentRecord,
)
from apps.graduation.models import (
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


def load_student_bucket_overrides(student: StudentRecord) -> dict[str, str]:
    """課程 → 學分桶 prefix overrides from the student's identity rules.

    Real 課程架構 imports link each course to a specific rule. A linked
    course must accrue into THAT rule's bucket — longest-prefix matching
    alone misfiles CSU-coded electives (e.g. 作業系統 CSU0033, linked to
    the CSC-prefixed 系選修 rule) into the 系必修 bucket. Required links
    win when a course is linked to several rules.
    """
    if not student.pk:
        return {}
    links = (
        RequirementCourseRecord.objects
        .filter(rule__requirement__student_identities__student=student)
        .select_related("rule", "course")
        .order_by("course__code")
    )
    overrides: dict[str, str] = {}
    required_codes: set[str] = set()
    for link in links:
        code = link.course.code
        if link.is_required:
            overrides[code] = link.rule.code_prefix
            required_codes.add(code)
        elif code not in required_codes:
            overrides[code] = link.rule.code_prefix
    return overrides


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


def load_student_total_completed_credits(student: StudentRecord) -> int:
    """Every completed credit the student has earned, counted once per course.

    Drives the F10 總學分 gate: the graduation minimum (含自由選修) is
    checked against this single sum, not against the three rule buckets, so
    a course that satisfies a bucket AND counts toward the total is never
    added twice. ``credits_earned`` wins over the catalog credits when set
    (transfer / re-take adjustments).

    The (student, course, semester) unique constraint lets a re-taken-for-
    grade course carry two COMPLETED rows for the same course. A course
    counts once toward the graduation total, so rows are de-duplicated by
    course code (keeping the largest per-row credit value) before summing —
    otherwise a re-taken 3-credit course would inflate the total to 6 and
    could clamp the total-credit deficit to 0, flipping 不可畢業 to 可畢業.
    Falls back to the bucket snapshot when it is larger, so directly-seeded
    buckets without matching enrollment rows (legacy / fixture data) don't
    read as a spurious total-credit shortfall.
    """
    if not student.pk:
        return 0
    credits_by_course: dict[tuple[str, str], int] = {}
    for enrollment in (
        StudentCourseEnrollmentRecord.objects
        .filter(
            student=student,
            status=StudentCourseEnrollmentRecord.Status.COMPLETED,
        )
        .select_related("course")
    ):
        credits = (
            enrollment.credits_earned
            if enrollment.credits_earned is not None
            else enrollment.course.credits
        )
        # De-duplicate on the course's real identity ``(school, code)`` — the
        # ``CourseRecord`` unique key — not ``code`` alone. Two cross-school
        # courses that share a code text are distinct courses and must both
        # count; collapsing them on ``code`` would drop one.
        key = (enrollment.course.school, enrollment.course.code)
        credits_by_course[key] = max(credits_by_course.get(key, 0), credits)
    enrollment_total = sum(credits_by_course.values())
    bucket_total = sum(load_student_taken_credits(student).values())
    return max(enrollment_total, bucket_total)


def graduation_credit_threshold(student: StudentRecord) -> int:
    """Binding graduation minimum across the student's joined identities.

    Each identity carries its own ``total_required_credits``; the largest
    (the 主修's 128-style figure dwarfs a 20-credit 輔系) is the overall
    graduation bar the F10 total-credit gate checks against. Returns 0 for an
    unsaved student or one whose identities all store 0 (legacy rows), which
    makes the gate a no-op there rather than a false negative.
    """
    if not student.pk:
        return 0
    values = (
        StudentIdentityRecord.objects
        .filter(student=student)
        .values_list("requirement__total_required_credits", flat=True)
    )
    return max(values, default=0)


def build_offering_semesters(
    course_codes: set[str],
    *,
    school: str,
    target_semester: str,
    current: tuple[int, int] = current_semester.TUPLE,
    regular_window: int = 3,
    regular_min_years: int = 2,
) -> dict[str, tuple[str, ...]]:
    """Real open-course history for UC-7 feasibility, from ``core.CourseOffering``.

    Replaces the hand-written ``graduation.CourseOfferingRecord`` (19 rows)
    with the fixture's real cross-semester offering data so a 課程架構
    staple that is offered every year is no longer mis-reported as 沒有可用
    開課紀錄.

    Heuristic (documented per the requirement): a course is a *yearly
    staple* in a given term when ``core.CourseOffering`` shows it in that
    term in at least ``regular_min_years`` of the last ``regular_window``
    academic years. Such (course, term) pairs are projected forward to every
    academic year up to the target year, so even a target that sits past the
    latest real row still sees the course as available.

    The returned semesters model "when can the student actually take this
    before the target". Only verbatim history from ``current`` onward is kept
    (a still-live offering); past terms strictly before ``current`` are
    dropped because they are no longer takeable. A course that was offered
    only long ago and then stopped (and is not a recent staple) therefore
    yields an empty tuple, so the domain correctly flags it 沒有可用開課紀錄
    rather than mistaking a stale pre-target row for availability. A course
    with no history at all is simply absent from the result.

    This stays in the apps layer (ORM lives here); the returned plain
    ``{code: (semester, ...)}`` dict is what the pure-domain checker consumes.
    """
    if not course_codes:
        return {}

    offered: dict[str, set[tuple[int, int]]] = {}
    for code, year, term in (
        CourseOffering.objects
        .filter(school=school, course_code__in=course_codes)
        .values_list("course_code", "year", "term")
    ):
        offered.setdefault(code, set()).add((int(year), int(term)))

    current_year, _current_term = current
    target_year, _target_term = semester_key(target_semester)
    window_years = set(range(current_year - regular_window + 1, current_year + 1))

    result: dict[str, tuple[str, ...]] = {}
    for code, history in offered.items():
        # Keep only still-takeable verbatim history (>= the current term);
        # strictly-past offerings are gone and must not read as availability.
        semesters = {
            f"{year}-{term}"
            for year, term in history
            if (year, term) >= current
        }
        for term in {term for _year, term in history}:
            years_in_term = {year for year, t in history if t == term}
            if len(years_in_term & window_years) >= regular_min_years:
                for year in range(min(years_in_term), target_year + 1):
                    semesters.add(f"{year}-{term}")
        result[code] = tuple(sorted(semesters, key=semester_key))
    return result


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
    # ENROLLED rows (this term's courses, currently being taken) count
    # as scheduled work for feasibility, exactly like PLANNED rows —
    # otherwise a required course the student is sitting in right now
    # gets flagged 尚未排入 as a risk.
    planned_course_semesters = {
        record.course.code: record.semester
        for record in (
            StudentCourseEnrollmentRecord.objects
            .filter(
                student=student,
                status__in=[
                    StudentCourseEnrollmentRecord.Status.PLANNED,
                    StudentCourseEnrollmentRecord.Status.ENROLLED,
                ],
            )
            .select_related("course")
        )
    }
    course_offering_semesters = build_offering_semesters(
        required_course_codes,
        school=student.school,
        target_semester=target_semester,
    )

    return GraduationPlan(
        target_semester=target_semester,
        completed_course_codes=completed_course_codes,
        planned_course_semesters=planned_course_semesters,
        required_courses=required_courses,
        course_offering_semesters=course_offering_semesters,
        identity_credit_deficits=deficit_report.per_identity,
        total_required_credits=graduation_credit_threshold(student),
        total_completed_credits=load_student_total_completed_credits(student),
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


# ---------------------------------------------------------------------------
# Target-semester math shared by UC-7 feasibility and UC-4 compare
# ---------------------------------------------------------------------------

# Tab definitions for a "typical" 4-year track. Each entry is
# (grade_year, term, label_prefix) where label_prefix is the Chinese
# academic-class label. Grade 5 means the term sits one year past the
# senior year, i.e. delayed graduation.
FEASIBILITY_TAB_DEFS: tuple[tuple[int, int, str], ...] = (
    (3, 2, "大三下"),
    (4, 1, "大四上"),
    (4, 2, "大四下"),
    (5, 1, "延畢一學期"),
)


def _format_semester(year: int, term: int) -> str:
    return f"{year}-{term}"


def compute_feasibility_tabs(
    grade: int,
    current_semester: tuple[int, int] = current_semester.TUPLE,
) -> list[dict]:
    """Derive target-semester tabs from student grade + current term.

    Given the student is currently in grade ``G`` during academic year
    ``Y`` term ``T``, term ``(g, t)`` of a 4-year track corresponds to
    semester ``(Y - G + g, t)``.
    """
    current_year, current_term = current_semester
    safe_grade = max(1, grade)
    tabs: list[dict] = []
    for tab_grade, term, label_prefix in FEASIBILITY_TAB_DEFS:
        year = current_year - safe_grade + tab_grade
        semester = _format_semester(year, term)
        is_past = (year, term) < (current_year, current_term)
        is_current = (year, term) == (current_year, current_term)
        tabs.append({
            "semester": semester,
            "label": f"{label_prefix} ({semester})",
            "label_short": label_prefix,
            "is_past": is_past,
            "is_current": is_current,
        })
    return tabs


def default_target_semester(grade: int) -> str:
    """Pick the first non-past tab as the default graduation target."""
    tabs = compute_feasibility_tabs(grade)
    for tab in tabs:
        if not tab["is_past"]:
            return tab["semester"]
    return tabs[-1]["semester"]


def semesters_until(
    target_semester: str,
    current: tuple[int, int] = current_semester.TUPLE,
) -> int:
    """Regular semesters from the current term to ``target_semester``."""
    ty, tt = semester_key(target_semester)
    cy, ct = current
    return max(0, (ty - cy) * 2 + (tt - ct))


def sync_credit_buckets_from_completions(student: StudentRecord) -> None:
    """Recompute ``StudentCreditBucketRecord`` from COMPLETED enrollments.

    The graduation tracker reads earned credits from the bucket table,
    so manual edits on the 修課紀錄 page must flow through here or the
    dashboard would keep showing stale numbers. Buckets follow the
    ``code_prefix`` values of the student's joined identity rules with
    longest-prefix matching — the same bucketing the tracker itself
    applies to hypothetical versions.
    """
    from domain.graduation.tracker import (
        _find_bucket_prefix,
        _gather_rule_prefixes,
    )

    if not student.pk:
        return
    prefixes: set[str] = set()
    for identity in load_student_identities(student):
        prefixes |= _gather_rule_prefixes(identity.get_rules())
    overrides = load_student_bucket_overrides(student)

    completed = (
        StudentCourseEnrollmentRecord.objects
        .filter(
            student=student,
            status=StudentCourseEnrollmentRecord.Status.COMPLETED,
        )
        .select_related("course")
    )
    # De-duplicate by course before bucketing: a course re-taken for grade
    # carries two COMPLETED rows (the (student, course, semester) constraint
    # permits it) and must accrue into its bucket ONCE — keep the largest
    # per-row credit value — or a re-take would double the bucket and could
    # falsely satisfy it. Same root cause the total-credit gate guards against.
    credits_by_course: dict[tuple[str, str], tuple[str, int]] = {}
    for enrollment in completed:
        code = enrollment.course.code
        bucket = overrides.get(code) or _find_bucket_prefix(code, prefixes)
        if bucket is None:
            continue
        credits = (
            enrollment.credits_earned
            if enrollment.credits_earned is not None
            else enrollment.course.credits
        )
        # De-duplicate on the course's real identity ``(school, code)`` (the
        # ``CourseRecord`` unique key). Bucket/override lookup still keys on
        # ``code`` alone; only the re-take de-dup gains ``school`` so two
        # cross-school courses sharing a code are not wrongly merged.
        key = (enrollment.course.school, code)
        prev = credits_by_course.get(key)
        if prev is None or credits > prev[1]:
            credits_by_course[key] = (bucket, credits)

    totals: dict[str, int] = {}
    for bucket, credits in credits_by_course.values():
        totals[bucket] = totals.get(bucket, 0) + credits

    StudentCreditBucketRecord.objects.filter(student=student).delete()
    StudentCreditBucketRecord.objects.bulk_create([
        StudentCreditBucketRecord(
            student=student, code_prefix=prefix, earned_credits=earned,
        )
        for prefix, earned in sorted(totals.items())
    ])


def import_structure_entry(
    parsed: dict,
    *,
    dept_code: str,
    sst: str = "U1",
    year: int,
    cssgno: str = "",
    common_prefix: str = "01UG",
) -> dict:
    """Import one parsed 課程架構表 into the graduation rule tables.

    ``parsed`` is ``tools.scrapers.course_structure.parse_structure_pdf``
    output (live or from the committed JSON dump). Shared by the
    ``import_course_structure`` command and ``seed_data`` so neither
    needs pdfplumber at run time.

    Returns a summary dict: ``{"code", "name", "created", "rules":
    [(name, prefix, min, course_count)], "linked", "missing",
    "skipped_free"}``. Raises ``ValueError`` when the structure has no
    usable 系必修 section (some units publish atypical layouts).
    """
    from apps.core.models import CourseRecord

    sst_identity = {
        "U1": GraduationRequirementRecord.IdentityType.MAJOR,
        "U2": GraduationRequirementRecord.IdentityType.DOUBLE_MAJOR,
        "U3": GraduationRequirementRecord.IdentityType.MINOR,
    }
    sst_label = {"U2": "雙主修", "U3": "輔系"}

    # Sections are picked BY NAME because the layouts differ: U1 tables
    # run 校共同必修/系必修/系選修/自由選修, while 雙主修(U2)/輔系(U3)
    # tables are a two-section 必修課程/選修課程 shape.
    section_list = parsed["sections"]
    required_section = next(
        (
            s for s in section_list
            if "必修" in s["name"] and "共同" not in s["name"]
            and "自由" not in s["name"] and s["courses"]
        ),
        None,
    )
    if required_section is None:
        raise ValueError("必修 section missing or empty")
    elective_section = next(
        (
            s for s in section_list
            if "選修" in s["name"] and "必修" not in s["name"]
            and "自由" not in s["name"] and s is not required_section
            and s["courses"]
        ),
        None,
    )
    common_section = next(
        (s for s in section_list if "共同必修" in s["name"]), None,
    )
    free_section = next(
        (s for s in section_list if "自由選修" in s["name"]), None,
    )

    def letter_prefix(code: str) -> str:
        letters = []
        for ch in code:
            if ch.isalpha():
                letters.append(ch)
            else:
                break
        return "".join(letters)

    from collections import Counter

    # Dominant letter prefix — mixed-prefix departments (教育系 etc.)
    # have no common prefix, so the most frequent one keys the bucket.
    # Linked courses accrue by link overrides regardless, so the prefix
    # only routes UNLINKED courses and keys the bucket.
    required_prefix_counts = Counter(
        letter_prefix(c["code"]) for c in required_section["courses"]
    )
    required_prefix_counts.pop("", None)
    if not required_prefix_counts:
        raise ValueError("could not derive a 必修 code prefix")
    required_prefix = required_prefix_counts.most_common(1)[0][0]

    # Division-scoped structures get a cssgno-qualified code and the
    # 組別 name in the display label so e.g. 衛教系's two 學群 stay apart.
    code = f"{dept_code}-{sst}-{year}"
    if cssgno:
        code = f"{code}-{cssgno[:8]}"
    division = parsed.get("division_name", "")

    # Clean display name. The UI always renders the identity type label
    # (主修/雙主修/輔系) separately, and the courseap2 structure titles
    # for U2/U3 already end with it — the old builder appended it again
    # plus a 課程架構 boilerplate, producing dropdown rows like
    # 雙主修｜體育與運動科學系雙主修雙主修課程架構(115) (tester report).
    # Keep just 系所（組別・學年）; division-scoped rows without a parsed
    # division name fall back to the cssgno so same-named rows stay apart.
    dept_name = (parsed["department_name"] or "").strip()
    type_label = sst_label.get(sst, "")
    if type_label and dept_name.endswith(type_label):
        dept_name = dept_name[: -len(type_label)].strip()
    if division:
        suffix = f"（{division}・{year}）"
    elif cssgno:
        suffix = f"（{cssgno[:8]} 組・{year}）"
    else:
        suffix = f"（{year}）"
    requirement, created = GraduationRequirementRecord.objects.update_or_create(
        code=code,
        defaults={
            "identity_type": sst_identity.get(
                sst, GraduationRequirementRecord.IdentityType.MAJOR,
            ),
            "name": f"{dept_name}{suffix}"[:64],
            "academic_year": parsed["applicable_year"] or year,
            "total_required_credits": int(
                parsed["graduation_min_credits"] or 0,
            ),
        },
    )

    rule_plan: list[tuple[str, str, float, list[dict], bool]] = [
        (
            required_section["name"], required_prefix,
            required_section["min_credits"],
            required_section["courses"], True,
        ),
    ]
    if elective_section is not None:
        elective_counts = Counter(
            letter_prefix(c["code"]) for c in elective_section["courses"]
        )
        elective_counts.pop(required_prefix, None)
        elective_counts.pop("", None)
        if elective_counts:
            elective_prefix = elective_counts.most_common(1)[0][0]
        else:
            # Every elective shares the required prefix. Use a synthetic
            # bucket key (the '#' can never prefix-match a course code):
            # linked courses route into it via the link overrides, and
            # the two rules keep separate buckets instead of double
            # counting.
            elective_prefix = f"{required_prefix}#E"
        rule_plan.append((
            elective_section["name"], elective_prefix,
            elective_section["min_credits"],
            elective_section["courses"], False,
        ))
    if common_section is not None:
        rule_plan.append((
            common_section["name"], common_prefix,
            common_section["min_credits"], [], False,
        ))

    (
        RequirementRuleRecord.objects
        .filter(requirement=requirement)
        .exclude(name__in=[name for name, *_ in rule_plan])
        .delete()
    )

    linked = 0
    missing: list[str] = []
    for name, prefix, min_credits, courses, is_required in rule_plan:
        rule, _ = RequirementRuleRecord.objects.update_or_create(
            requirement=requirement,
            name=name,
            defaults={
                "code_prefix": prefix,
                "min_credits": int(min_credits),
            },
        )
        for course_data in courses:
            course = CourseRecord.objects.filter(
                code=course_data["code"],
            ).first()
            if course is None:
                missing.append(course_data["code"])
                continue
            RequirementCourseRecord.objects.update_or_create(
                rule=rule,
                course=course,
                defaults={"is_required": is_required},
            )
            linked += 1

    return {
        "code": requirement.code,
        "name": requirement.name,
        "created": created,
        "rules": [
            (name, prefix, min_credits, len(courses))
            for name, prefix, min_credits, courses, _req in rule_plan
        ],
        "linked": linked,
        "missing": sorted(set(missing)),
        "skipped_free": (
            f"{free_section['name']} {free_section['min_credits']} 學分"
            if free_section is not None else ""
        ),
    }
