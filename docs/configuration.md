# Configuration

```python
DATABASES = {
    "default": {
        "ENGINE": "django_dynamodb",
        "NAME": "myapp",
        "OPTIONS": {},
        "TEST": {"NAME": "test_myapp"},
    }
}
```

| Setting | Meaning |
| --- | --- |
| `ENGINE` | Always `django_dynamodb` |
| `NAME` | Table name prefix. One table per model, named `<NAME>_<app>_<model>`, plus `<NAME>_unique` and `<NAME>_counters`. Two projects sharing an account need distinct names |
| `TEST.NAME` | Prefix for the test database, defaults to `test_<NAME>` |

## OPTIONS

Every option is optional. Unknown values for enumerated
options raise a clear error at migration or query time.

### Connection

| Option | Default | Values |
| --- | --- | --- |
| `region_name` | boto3 chain | Any AWS region, for example `us-east-1` |
| `endpoint_url` | none | DynamoDB Local or moto endpoint, for example `http://localhost:8000`. Leave unset on AWS |
| `profile_name` | none | Named AWS profile used as source credentials |

### IAM role

| Option | Default | Values |
| --- | --- | --- |
| `role_arn` | none | ARN of an IAM role to assume, with automatic credential refresh |
| `role_session_name` | `django-dynamodb` | Session name shown in CloudTrail |
| `external_id` | none | External ID required by the role trust policy |
| `duration_seconds` | boto3 default | Assume role session duration in seconds |

Implicit environment roles, Lambda execution role, ECS task
role, EC2 instance profile and EKS IRSA, work through the
boto3 default credential chain and are the recommended
production path. Explicit `role_arn` covers cross-account
access. Never put keys in settings.

### Tables and indexes

| Option | Default | Values |
| --- | --- | --- |
| `billing_mode` | `PAY_PER_REQUEST` | `PAY_PER_REQUEST` for on-demand, near zero idle cost, or `PROVISIONED` for fixed capacity |
| `read_capacity` | none | Provisioned read capacity units per table, only with `PROVISIONED` |
| `write_capacity` | none | Provisioned write capacity units per table, only with `PROVISIONED` |
| `gsi_projection` | `ALL` | `ALL` projects every attribute into each GSI, faster reads with no hydration round trip, higher write and storage cost. `KEYS_ONLY` projects only keys, cheaper writes, reads pay a BatchGetItem. Accepts a dict per index name to mix |
| `gsi_wait_timeout` | `900` | Seconds migrations wait for a GSI to become ACTIVE before raising OperationalError |

### Reads and guardrails

| Option | Default | Values |
| --- | --- | --- |
| `consistent_read` | `False` | `True` for strong reads on base tables at double RCU cost. GSI reads are always eventually consistent |
| `strict_scan` | `False` | `True` refuses filtered Scan queries with NotSupportedError. Full listings still work |
| `scan_max_items` | none | Maximum items a Scan may evaluate before refusing |
| `aggregate_max_items` | `10000` | Maximum items in-memory aggregation may fetch before refusing |

### Writes

| Option | Default | Values |
| --- | --- | --- |
| `fk_integrity_check` | `True` | `True` verifies foreign keys with transactional ConditionCheck on every write. `False` skips the check, saving write capacity, and accepts dangling references if code writes bad keys |
