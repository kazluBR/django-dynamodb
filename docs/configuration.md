# Configuration

```python
DATABASES = {
    "default": {
        "ENGINE": "django_dynamodb",
        "NAME": "myapp",
        "PREFIX_NAME": "myapp",
        "OPTIONS": {},
        "TEST": {"PREFIX_NAME": "test_myapp"},
    }
}
```

| Setting | Meaning |
| --- | --- |
| `PREFIX_NAME` | Table name prefix, one table per model |
| `TEST.PREFIX_NAME` | Prefix for the test database |

## OPTIONS

| Option | Default | Meaning |
| --- | --- | --- |
| `region_name` | boto3 chain | AWS region |
| `endpoint_url` | none | DynamoDB Local or moto endpoint |
| `profile_name` | none | AWS profile for source credentials |
| `role_arn` | none | IAM role to assume, with automatic refresh |
| `role_session_name` | `django-dynamodb` | Assume role session name |
| `external_id` | none | External ID for assume role |
| `duration_seconds` | boto3 default | Assume role duration |
| `BILLING_MODE` | `PAY_PER_REQUEST` | Or provisioned with capacities |
| `READ_CAPACITY` / `WRITE_CAPACITY` | none | Provisioned throughput |
| `GSI_PROJECTION` | `KEYS_ONLY` | GSI projection |
| `consistent_read` | `False` | Strong reads on base tables, double RCU |
| `strict_scan` | `False` | Refuse filtered Scan queries |
| `scan_max_items` | none | Cap evaluated items per Scan |
| `AGGREGATE_MAX_ITEMS` | `10000` | Cap for in-memory aggregation |
| `FK_INTEGRITY_CHECK` | `True` | Transactional FK ConditionCheck |
| `gsi_wait_timeout` | `900` | Seconds to wait for GSI settling |

Implicit environment roles, Lambda execution role, ECS task role,
EC2 instance profile and EKS IRSA, work through the boto3 default
credential chain and are the recommended production path. Explicit
`role_arn` covers cross-account access. Never put keys in settings.
