"""F30: isolate existing 學程 (PROGRAM) rule credit-bucket keys in place.

The F30 fix keys a 學程 rule's credit bucket on a ``prefix#program_code``
isolation key so 系選修 CSC credits stop flooding the 學程 progress ring.
New seeds write that key, but rows seeded before the fix still carry the
plain prefix, and the seed no longer rewrites the demo timeline on a
populated DB (deploy-safety guard), so a redeploy would not convert them.
This data migration rewrites the already-stored PROGRAM rule prefixes so
the fix takes effect without a forced re-seed. Idempotent: a prefix that
already contains the separator is left untouched.
"""
from django.db import migrations

_SEP = "#"


def isolate_program_bucket_keys(apps, schema_editor):
    Rule = apps.get_model("graduation", "RequirementRuleRecord")
    rules = Rule.objects.filter(
        requirement__identity_type="program",
    ).select_related("requirement")
    for rule in rules:
        if _SEP not in rule.code_prefix:
            rule.code_prefix = f"{rule.code_prefix}{_SEP}{rule.requirement.code}"
            rule.save(update_fields=["code_prefix"])


def revert_program_bucket_keys(apps, schema_editor):
    Rule = apps.get_model("graduation", "RequirementRuleRecord")
    rules = Rule.objects.filter(requirement__identity_type="program")
    for rule in rules:
        if _SEP in rule.code_prefix:
            rule.code_prefix = rule.code_prefix.split(_SEP, 1)[0]
            rule.save(update_fields=["code_prefix"])


class Migration(migrations.Migration):

    dependencies = [
        ("graduation", "0005_alter_graduationrequirementrecord_code"),
    ]

    operations = [
        migrations.RunPython(
            isolate_program_bucket_keys, revert_program_bucket_keys,
        ),
    ]
