# Compiler spike findings (Task 0.2)

Question: can a Django database backend for DynamoDB intercept ORM
queries cleanly, by replacing `compiler_module` and reading the query
tree, instead of generating SQL and parsing it back?

Answer: yes, for the operations in scope. The spike in
`sample/django_dynamodb/compiler.py` implements create, get by primary
key, filter by indexed and non-indexed fields, filter traversing one
foreign key, reverse relations, order_by, slicing, count and
select_related, with tests in `tests/test_compiler_spike.py`. No SQL is
generated or parsed, no ORM fork, no monkey patching. The interception
point Django documents for third-party backends is enough.

## What the query tree exposes

- `Query.where` is a `WhereNode` tree of `Lookup` objects. Each lookup
  carries `lookup_name`, a left-hand side that is usually a `Col`
  (table alias plus target field) and the right-hand value. AND/OR
  connectors and negation are explicit, so predicate evaluation in
  memory is a small recursive walk.
- `Query.alias_map` describes every join: table name, parent alias,
  join field and nullability. That is enough to tell a base-table
  column from a foreign key traversal (`author__name=...`) and to find
  the related model.
- `setup_query()` on the base compiler builds `select`, `klass_info`
  and `annotation_col_map` without generating SQL. Returning rows as
  tuples in `select` order lets Django build model instances and
  populate `select_related` caches itself, including the related
  object columns appended by the join. The backend only has to supply
  values in the right positions.
- `Query.order_by`, `low_mark`/`high_mark`, `distinct`, `combinator`
  and `group_by` are plain attributes, so unsupported shapes can be
  refused explicitly instead of silently mishandled.
- Insert arrives as `query.objs` plus `query.fields`, with
  `pre_save_val` and `prepare_value` helpers on the base insert
  compiler. Declaring `can_return_columns_from_insert` makes Django
  accept the generated primary key back from the compiler.
- `count()` arrives as a `Count` annotation on the plain query when
  the queryset is not sliced or distinct, and as an aggregate compiler
  over an inner query when it is. Both paths have to be handled.

## Access paths chosen by the spike

- Exact primary key lookup at the top level: GetItem.
- Exact foreign key lookup at the top level: Query on the
  `<column>-index` GSI. This is also the reverse relation path
  (`author.book_set.all()` is a filter on `author_id`).
- Everything else: paginated Scan, then predicate, ordering and
  slicing in memory.
- `select_related` one level: one BatchGetItem per related table,
  chunked at 100 keys, values placed into the row positions Django
  expects for the joined columns.
- Auto primary keys: an atomic counter item per table
  (`UpdateExpression ADD`), not `max(id) + 1`.

The chosen path is recorded on `connection.last_query_plan` and logged,
so tests assert the path, not just the result.

## What the tree does not expose, or exposes awkwardly

- There is no cost model. The tree does not say whether a filter is
  cheap or a full table scan; the backend decides, and a wrong or
  lazy decision hides DynamoDB cost inside innocent ORM code. This is
  the main design risk of the whole project, and it needs guardrails
  (scan limits, strict mode, telemetry) before any production use.
- Expressions are open-ended. `F()`, functions, `Case/When`,
  annotations and aggregates other than Count all appear as
  expression objects the backend must either evaluate or refuse. The
  spike refuses them with `NotSupportedError`; a real backend needs an
  explicit support matrix.
- Nested traversal and nested `select_related` need recursive join
  resolution. The spike supports one level and refuses deeper shapes.
- `exists()`, `values()`, `only()`/`defer()`, M2M, bulk operations,
  update and delete each have their own compiler or query shape. None
  of them are proven by this spike.
- Transactions have no representation in the query tree. Atomicity,
  savepoints and rollback are wrapper-level concerns and remain
  unimplemented (`supports_transactions` is False).
- The compiler API is internal Django API. `select` entries are
  3-tuples in Django 4.2, `results_iter` expects chunks of rows, and
  these details can change between Django versions. Supported Django
  versions must be declared and tested in CI.

## Version evidence

The spike was first validated on Django 4.2.30, the line the sample
project was generated with. That line is out of support and is not a
support promise. After the version policy decision, the same suite
was run unchanged on the declared matrix edges available here:

- Django 6.1.4, Python 3.12: 21 tests passing, including against a
  local DynamoDB API endpoint with fake credentials.
- Django 5.2.20 LTS, Python 3.12: 21 tests passing.

No code changes were needed between 4.2, 5.2 and 6.1 for the spike
surface, which is a good sign for the internal compiler API, not a
guarantee. The full CI matrix is a packaging task (Task 1.1).

## Assumptions the spike does not prove

- **Schema is provisioned by hand.** The tests create the tables, the
  `<column>-index` GSI for the foreign key and the counters table via
  boto3, following the naming convention the backend assumes:
  `<prefix>_<db_table>` tables, partition key named after the primary
  key column, one GSI per foreign key. Migrations creating that
  schema are Phase 4, and automatic GSI creation is Phase 2. If a
  foreign key GSI does not exist, the Query path fails at runtime.
- **Eventual consistency is invisible in tests.** GetItem and GSI
  Query use eventually consistent reads as written, and moto does not
  reproduce propagation delay. On real DynamoDB, a create followed by
  a foreign key filter may briefly miss the new item, and GSI reads
  are never strongly consistent. The consistency policy is a Task 0.3
  decision.
- **Scan and count load items into memory.** Scan pagination is
  correct, but all items are accumulated before filtering, ordering,
  slicing or counting, and count reads items instead of using a
  reduced projection. Correct for a spike, not a default behavior
  without set limits, strict mode and telemetry.
- **Type coverage is narrow.** Two models exercise CharField,
  IntegerField, ForeignKey and auto primary keys. Dates, datetimes,
  Decimal, UUID, JSON, boolean, natural and UUID primary keys are
  unproven, and type conversion is minimal.

## Honesty fixes after review

An independent review found cases where the spike would silently
return wrong results or fake a guarantee. Those now refuse or fail
explicitly, with tests: Count with distinct, filter or a non-PK field;
`select_for_update()`; insert overwriting an existing primary key
(now a conditional write raising `IntegrityError`, with the auto-PK
counter advanced past explicit numeric PKs); and `on_conflict` insert
options.

## Verdict

Continue. The central thesis holds: the query tree is a clean
interception point, and the operations a typical Django application
uses most can be mapped to GetItem, GSI Query, BatchGetItem and Scan
with honest refusals for the rest. The hard problems ahead are not
interception; they are cost guardrails, constraints, transactions,
migrations and compatibility breadth, which is what the later phases
are for.
