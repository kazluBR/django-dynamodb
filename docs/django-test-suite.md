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

## Failure inventory after Task 5.6

Task 5.6 implemented distinct, ordering by F and
expressions, model instance where a PK is expected,
Now and DatabaseDefault on insert, subquery in __in
and ColPairs. The inventory had attributed about 69
cases to those causes; the net pass gain was 13
(basic +2, queries +10, many_to_one +1). The
inventory counts cases that touch a cause, not cases
that cause alone resolves: many tests stack several
unsupported shapes, so fixing one moves them from
error to assertion failure instead of passing.
Ordering stayed at 17 of 43 for the same reason: its
expression-ordering cases also exercise nulls
ordering, related-field ordering and annotation
ordering that remain incomplete.

What remains, largest first:

- Exists subqueries: 25 in queries, deliberately out
  of 5.6, candidate for its own task after 0.1.0.
- Aggregation over expressions and unsupported
  aggregate functions refuse explicitly.
- Parent-link fields returning None in model
  inheritance select paths: about 6.
- RawSQL through extra(): 11, structural.
- Tests asserting SQL text or exact query counts:
  about 20, test-only.
- IntegrityError-not-raised cases mocking database
  races: 7 in get_or_create.
