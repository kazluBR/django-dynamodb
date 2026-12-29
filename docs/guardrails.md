# Guardrails and telemetry

## Logging

Everything logs through `django.db.backends.dynamodb`,
following Django's own pattern. Query plans log at
DEBUG. A filtered Scan logs at WARNING with table,
model and evaluated item count, deduplicated per table
and query shape per process, because an index could
fix it. A full listing with no filter logs at DEBUG
only: changelist, FK dropdown and objects.all() have
no corrective action inside this design.

Silence or harden with standard LOGGING:

```python
LOGGING = {
    "loggers": {
        "django.db.backends.dynamodb": {"level": "ERROR"},
    }
}
```

## Strict scan mode

`OPTIONS["strict_scan"] = True` refuses filtered
queries that would Scan, raising NotSupportedError;
full listings still work so the Admin does not break.
`OPTIONS["scan_max_items"]` caps evaluated items for
both cases with an explicit error. Exact lookups
on unique fields or unique pairs resolve through the
unique shadow item to the primary key and then
GetItem, with no Scan and no extra GSI, so contrib
lookups by username or app_label stay index-free and
fast.

## Consistent reads

`OPTIONS["consistent_read"] = True` applies
ConsistentRead to base-table reads: GetItem,
BatchGetItem, Scan and the unique shadow lookup.
Strongly consistent reads cost twice the read capacity
units of eventual reads. GSI reads are always
eventually consistent; DynamoDB offers no option
there, so reverse relations and FK traversals can lag
a just-written item regardless of this setting.

There is no per-model granularity: the option is
connection-wide, decided before the 0.1.0 OPTIONS
surface freezes.

## IAM roles

Two paths, no keys in settings either way:

- Implicit environment role, recommended in
  production: Lambda execution role, ECS task role,
  EC2 instance profile or EKS IRSA resolve through
  boto3's default credential chain with no
  configuration.
- Explicit assume role for cross-account access:

```python
DATABASES = {
    "default": {
        "ENGINE": "django_dynamodb",
        "OPTIONS": {
            "role_arn": "arn:aws:iam::123456789012:role/app",
            "role_session_name": "my-service",
            "external_id": "shared-secret-id",
            "duration_seconds": 3600,
            # Optional source credential:
            "profile_name": "source-profile",
        },
    }
}
```

Credentials refresh automatically before expiry
through botocore, and one session is shared between
the resource and the transact client.
