# Django test suite against this backend

Run on 2026-12-28 against Django 6.1 (stable/6.1.x) with
moto server as the DynamoDB endpoint. No failures are
hidden behind skips: skipped counts are Django's own
feature-based skips.

| Module | Tests | Pass | Fail | Error | Skip |
| --- | ---: | ---: | ---: | ---: | ---: |
| basic | 83 | 67 | 5 | 9 | 2 |
| queries | 507 | 263 | 51 | 89 | 103 |
| aggregation | 168 | 30 | 18 | 93 | 27 |
| model_inheritance | 59 | 49 | 10 | 0 | 0 |
| many_to_one | 51 | 36 | 1 | 14 | 0 |
| many_to_many | 42 | 26 | 6 | 6 | 4 |
| one_to_one | 47 | 41 | 2 | 4 | 0 |
| get_or_create | 49 | 19 | 4 | 24 | 2 |
| or_lookups | 11 | 11 | 0 | 0 | 0 |
| ordering | 43 | 17 | 3 | 23 | 0 |

## Main failure categories

- `update_or_create` calls `select_for_update()`
  internally; this backend refuses it explicitly by
  design (see docs/locking.md). This is the largest
  single category in get_or_create.
- Aggregation over expressions and unsupported
  aggregate functions refuse explicitly.
- Raw SQL, database functions without an in-memory
  equivalent and introspection of SQL-specific features
  error instead of returning wrong results.
- Ordering by related fields and some inheritance
  shapes are incomplete.

## Reproducing

```bash
git clone --depth 1 --branch stable/6.1.x \
  https://github.com/django/django.git
cp tests/django_suite/test_dynamodb.py django/tests/
pip install "moto[server]" "responses==0.24.1"
python -m moto.server -p5000 &
cd django/tests
AWS_ACCESS_KEY_ID=fake AWS_SECRET_ACCESS_KEY=fake \
PYTHONPATH=/path/to/django-dynamodb/src:$PWD/..:$PWD \
python runtests.py basic --settings=test_dynamodb
```

Against DynamoDB Local, set `DYNAMODB_ENDPOINT_URL`
instead of running moto server.
