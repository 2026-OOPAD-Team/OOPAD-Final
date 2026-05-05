from apps.core.models import StudentRecord
from apps.graduation.models import (
    GraduationRequirementRecord,
    RequirementRuleRecord,
    StudentCreditBucketRecord,
    StudentIdentityRecord,
)
from domain.graduation.identity_profile import (
    DoubleMajor,
    IdentityProfile,
    Major,
    Minor,
    Program,
)
from domain.graduation.rule_node import CreditRule, RuleGroup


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
