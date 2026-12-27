# django-dynamodb-backend

An experimental Django database backend for Amazon DynamoDB. The goal is a
real backend, used through Django models and the ORM with no changes in the
other application layers, instead of a separate DynamoDB model layer.

## Status: alpha

This is an alpha release, published to claim the distribution name
while the project completes its hardening phase. It is installable
and usable for evaluation, but it is not production ready yet.

What already works, with tests: CRUD through the ORM with no changes
in the other application layers, relationships including reverse
relations and many-to-many, unique and check constraints, bulk
operations, buffered transactions with savepoints and foreign key
integrity checks, migrations creating and altering tables and GSIs,
introspection and inspectdb, test database creation by table prefix,
aggregation and annotation, and common expressions in filters,
updates and annotations. The basic Django Admin runs on DynamoDB
without swapping any contrib app.

What is still missing: the hardening phase with the full contrib
flow, the Django test suite matrix, scan guardrails and telemetry,
and explicit IAM role assumption. Unsupported operations refuse
explicitly with `NotSupportedError` instead of returning wrong
results, and scans log a warning naming the table.

Do not use it for real data yet.

## Running the tests

Declared Django support is 5.2 LTS and 6.1, with 6.1 as the
development reference. The suite is validated on Django 6.1.4 and
5.2.20 with Python 3.12.

From the repository root, with Django, boto3 and moto installed:

```powershell
python -m unittest discover -s tests -v
```

Without `DYNAMODB_ENDPOINT_URL` set, the tests run against moto
in-process. With it set to a DynamoDB Local endpoint and fake AWS
credentials in the environment, the same tests run against that
endpoint.

## Configuration

Point `DATABASES` at the backend. No credentials go in settings: boto3
resolves them through its default credential chain (environment variables,
shared config or credentials files, a named profile, or an IAM role). The
backend refuses `AWS_ACCESS_KEY_ID` and `AWS_SECRET_ACCESS_KEY` keys in
`DATABASES` so keys cannot end up committed to source control.

```python
DATABASES = {
    "default": {
        "ENGINE": "django_dynamodb",
        "PREFIX_NAME": "sample",
        "REGION": "us-east-1",
        # Optional, for DynamoDB Local or another local endpoint:
        # "ENDPOINT_URL": "http://localhost:8000",
        # Optional, to select a profile from the shared AWS config:
        # "PROFILE_NAME": "my-profile",
    }
}
```

`REGION`, `ENDPOINT_URL` and `PROFILE_NAME` can also be given through the
standard `OPTIONS` dict as `region_name`, `endpoint_url` and `profile_name`.

For local development against DynamoDB Local, set the endpoint and provide
fake credentials through environment variables, for example in PowerShell:

```powershell
$env:DYNAMODB_ENDPOINT_URL = "http://localhost:8000"
$env:AWS_ACCESS_KEY_ID = "fake"
$env:AWS_SECRET_ACCESS_KEY = "fake"
$env:AWS_REGION = "us-east-1"
python manage.py check
```

The sample project in `sample/` reads `DYNAMODB_ENDPOINT_URL`, `AWS_REGION`
and `DJANGO_SECRET_KEY` from the environment.

## Security note

Never commit AWS credentials or a real Django `SECRET_KEY` to this
repository. An AWS access key was committed in the sample settings in an
early prototype commit. Removing it from the current code does not revoke
it: that key must be revoked or rotated in IAM, and it remains in the git
history until the history is rewritten. Treat any credential that has been
committed as compromised.

## License

BSD 3-Clause. See `LICENSE`.
