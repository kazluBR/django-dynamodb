# Architecture decisions

Status: accepted, 2026-12-26. This document records the decisions
that govern the backend from Phase 1 on. It is the contract the
implementation is built against; changing a decision means
updating this document in the same pull request.

Evidence: the Task 0.2 compiler spike
(`docs/compiler-spike.md`) proved the interception point and the
access paths below against Django 6.1.4 and 5.2.20.

## Goal and non-goal

Goal: a real Django database backend for DynamoDB. Application
code, models, migrations workflow and the Admin keep working
without changes in other layers; swapping `DATABASES` is the
integration point.

Non-goal: relational equivalence. This is a Django CRUD backend
on DynamoDB with declared limits, not a universal PostgreSQL
replacement. Where DynamoDB cannot do what SQL does, the backend
either emulates it at a documented cost or refuses explicitly.
Silent wrong answers are never acceptable.

Scope commitment: Phases 1 and 2 (packaging, transparent CRUD,
relationships, constraints) plus the Task 2.5 Admin smoke test.
A re-evaluation gate follows before Phase 3; later phases are
not pre-committed.

## Decision 1: replace the compiler, never parse SQL

The backend sets `compiler_module` and reads the ORM query tree
(`Query.where`, `alias_map`, `order_by`, annotations) directly,
as the spike proved. Generating SQL and parsing it back was
rejected: it loses types, join structure and intent that the
tree already carries.

Consequence: the backend depends on Django compiler internals.
That dependency is managed, not hidden: declared support is
Django 5.2 LTS and 6.1, development reference is the current
6.1.x, and the test matrix runs both lines.

## Decision 2: one table per model, prefixed

Each model maps to its own DynamoDB table, named with a
configurable prefix. Single-table design with partition and sort
keys is a possible future opt-in, not the default: it forces
application-level key design, which contradicts the goal of no
changes in other layers.

Secondary access uses global secondary indexes named after the
column (`<column>-index`), created for foreign keys and fields
declared with `db_index=True`.

## Decision 3: access paths are explicit and observable

The compiler chooses, in order:

1. Exact primary key lookup: GetItem.
2. Exact lookup on an indexed column: Query on its GSI. Reverse
   relations take this path.
3. Everything else: paginated Scan with predicate evaluation,
   ordering and slicing in memory.

The chosen path is recorded on the connection and logged, so a
Scan is never a silent surprise; it is a visible cost decision
the developer can fix with an index. `select_related` resolves
one level with BatchGetItem per related table.

## Decision 4: primary keys

UUID is the recommended default primary key for new models: no
coordination, no hot partition from sequential keys. Atomic
counters (one counter item per table, `UpdateExpression ADD`)
exist only as compatibility for `AutoField`/`BigAutoField` and
contrib apps that assume integer keys.

## Decision 5: honest features, explicit refusals

`DatabaseFeatures` declares only what the backend actually
does. Unsupported query shapes raise `NotSupportedError` with a
message naming the shape: distinct, combinators, grouped
aggregation, nested traversal beyond one level, non-field
ordering, cursor results, unsupported lookups, and insert
conflict options, until a later phase implements them
deliberately.

Emulation is allowed only where its cost is bounded and
documented: in-memory predicate evaluation after Scan,
in-memory ordering and slicing, and buffered transactions if
Phase 3 adopts them. Each emulation states its cost in the
docs, because on DynamoDB a Scan is a bill, not just latency.

## Decision 6: consistency is declared, not implied

Reads are eventually consistent by default, matching DynamoDB.
Strongly consistent reads are an explicit opt-in where the
backend exposes them, never a silent default that doubles read
cost. Conditional writes protect primary key uniqueness:
inserting a duplicate key raises `IntegrityError`, as Django
code expects.

## Decision 7: version and packaging policy

- Python >= 3.10.
- Django >= 5.2, < 6.2 declared; 5.2 LTS and 6.1 tested, with a
  slim 6.0 row while it remains in security support.
- The repository stays private until the first functional
  version; it is an open-source community project after that.
- The PyPI name `django-dynamodb-backend` is taken by a project
  with a different contract, so publication needs a different
  distribution name, decided in Phase 6.

## Re-evaluation gate

After Phase 2 and the Admin smoke test, the project pauses and
re-evaluates with evidence: Admin behavior, Scan costs in
realistic queries, and compiler-internal churn across the
supported Django lines. Continuing to Phase 3 is a decision
made then, not a default.
