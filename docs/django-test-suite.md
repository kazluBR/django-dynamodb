# Django test suite against this backend

Run on 2026-12-28, updated after Task 5.6 against Django 6.1 (stable/6.1.x) with
moto server as the DynamoDB endpoint. No failures are
hidden behind skips: skipped counts are Django's own
feature-based skips.

| Module | Tests | Pass | Fail | Error | Skip |
| --- | ---: | ---: | ---: | ---: | ---: |
| basic | 83 | 69 | 6 | 6 | 2 |
| queries | 507 | 273 | 60 | 70 | 103 |
| aggregation | 168 | 30 | 18 | 93 | 27 |
| model_inheritance | 59 | 49 | 10 | 0 | 0 |
| many_to_one | 51 | 37 | 2 | 12 | 0 |
| many_to_many | 42 | 26 | 6 | 6 | 4 |
| one_to_one | 47 | 41 | 2 | 4 | 0 |
| get_or_create | 49 | 38 | 8 | 1 | 2 |
| or_lookups | 11 | 11 | 0 | 0 | 0 |
| ordering | 43 | 17 | 4 | 22 | 0 |

## Main failure categories

- Plain `select_for_update()` is a documented no-op
  read, because `update_or_create` calls it internally
  without consulting `has_select_for_update`; the
  nowait, skip_locked and of variants refuse explicitly
  (see docs/locking.md).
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

## Failure inventory by cause

Cheap or medium wins, counted across basic, queries,
ordering and the relationship modules:

- Ordering by F() and expressions: 16 in ordering.
  The expression evaluator already exists; ordering
  needs to use it.
- distinct(): 18 across queries and many_to_one.
  In-memory deduplication over fetched rows.
- Exists subqueries: 25 in queries. Evaluate the inner
  query per outer row or once with correlation.
- Subquery in __in returning a Query object: 8.
- ColPairs lookups on related fields: 6.
- Now() and DatabaseDefault as insert values: 6.
- Model instance passed where a pk is expected in
  some lookup paths: about 15 across modules.
- Parent-link fields returning None in model
  inheritance select paths: about 6.

Structural or test-only, not planned as fixes:

- RawSQL through extra(): 11. No SQL exists to run.
- Tests asserting on SQL text (JOIN, INSERT INTO) or
  exact query counts: about 20. Our query log records
  DynamoDB plans, not SQL.
- IntegrityError-not-raised cases that mock database
  races: 7 in get_or_create.
- Aggregation over expressions and unsupported
  aggregate functions refuse explicitly.
