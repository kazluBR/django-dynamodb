# django-dynamodb

A real Django database backend for Amazon DynamoDB. You change the
`ENGINE` and keep using Django models, the ORM, migrations, auth,
sessions and the Admin. No separate DynamoDB model layer, no contrib
app swaps.

## Status

Version 0.1.0 is the first functional release. It was validated on
real AWS with a bookstore sample covering catalog, login, orders and
the Admin, plus the official Django test suite matrix in
[docs/django-test-suite.md](docs/django-test-suite.md). The API can
still change before 1.0.0.

## Support

| Component | Versions |
| --- | --- |
| Python | 3.10 and newer |
| Django | 5.2 LTS, 6.1 |
| DynamoDB | AWS, DynamoDB Local, moto |

## Quick start

```bash
pip install django-dynamodb
```

```python
DATABASES = {
    "default": {
        "ENGINE": "django_dynamodb",
        "NAME": "myapp",
        "OPTIONS": {"region_name": "us-east-1"},
    }
}
```

Then run `python manage.py migrate` as usual. Tables and GSIs are
created from your models: NAME is the prefix of every table, so
NAME "myapp" creates tables named myapp_<model>, one table per
model, a GSI per
foreign key and `db_index` field, on-demand billing by default.
Provisioning on real AWS takes minutes because GSI creation is
asynchronous; the schema editor waits for indexes to settle.

UUID primary keys are the recommended default for new models.
AutoField works through an atomic counter for contrib compatibility.

## How queries map

Exact primary key lookups use GetItem. Foreign key, `db_index` and
`Meta.indexes` filters use GSI Query. Unique field lookups resolve
through shadow items, including `iexact`. Everything else falls back
to Scan with in-memory evaluation, and a filtered Scan logs a
warning because an index could fix it. Text search scans; design a
search index or use an external search service.

Transactions are buffered and flushed as one TransactWriteItems at
commit, limited to 100 items and 4 MB by DynamoDB. Larger bulk work
must be sliced by hand. There is no pessimistic locking;
`select_for_update()` is a documented no-op and the pattern is
conditional writes with a version field. See
[docs/locking.md](docs/locking.md) and
[docs/guardrails.md](docs/guardrails.md).

## When not to use it

Relational workloads that lean on joins, complex aggregation over
large tables, full-text search, or strict serializable transactions
belong on a relational database. This backend declares its limits
and refuses unsupported operations explicitly instead of returning
wrong results. See [docs/limitations.md](docs/limitations.md) and
[docs/comparison.md](docs/comparison.md).

## Documentation

- [Configuration](docs/configuration.md)
- [Feature matrix](docs/features.md)
- [Guardrails and telemetry](docs/guardrails.md)
- [Locking](docs/locking.md)
- [Limitations](docs/limitations.md)
- [Comparison](docs/comparison.md)
- [Django test suite matrix](docs/django-test-suite.md)
- [Test database creation](docs/test-creation.md)
- [Changelog](CHANGELOG.md)

## License

BSD 3-Clause, the same license as Django.
