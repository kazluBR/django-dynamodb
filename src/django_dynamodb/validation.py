from django.core import checks
from django.db.backends.base.validation import BaseDatabaseValidation
from django.db.models import CompositePrimaryKey, GeneratedField


class DatabaseValidation(BaseDatabaseValidation):
    """Explicit refusals for field shapes without a design yet.

    CompositePrimaryKey, GeneratedField and expression db_default
    are refused at system check time instead of failing obscurely
    at query time. Each refusal lifts in the task that designs
    and tests the behavior.
    """

    def check_field(self, field, **kwargs):
        errors = super().check_field(field, **kwargs)
        if isinstance(field, CompositePrimaryKey):
            errors.append(
                checks.Error(
                    "CompositePrimaryKey is not supported by the "
                    "DynamoDB backend yet.",
                    obj=field,
                    id="django_dynamodb.E001",
                )
            )
        if isinstance(field, GeneratedField):
            errors.append(
                checks.Error(
                    "GeneratedField is not supported by the "
                    "DynamoDB backend yet.",
                    obj=field,
                    id="django_dynamodb.E002",
                )
            )
        db_default = getattr(field, "db_default", None)
        if db_default is not None and hasattr(db_default, "resolve_expression"):
            errors.append(
                checks.Error(
                    "Expression db_default is not supported by the "
                    "DynamoDB backend yet.",
                    obj=field,
                    id="django_dynamodb.E003",
                )
            )
        return errors
