# Feature matrix

Status per area: supported, partial with the limit named,
or refused with an explicit error. Nothing degrades
silently.

## ORM

| Feature | Status |
| --- | --- |
| CRUD by primary key | Supported, GetItem and conditional writes |
| Filters, Q objects, exclude | Supported, GSI Query when indexed, Scan with warning otherwise |
| Text search contains/icontains | Partial, Scan with a warning pointing to search design or an external service |
| Ordering and slicing | Supported, in memory after fetch |
| distinct | Supported, in memory |
| values and values_list | Supported |
| Exists subqueries | Refused, NotSupportedError |
| Subquery in __in | Supported |
| Raw SQL, extra | Refused, NotSupportedError |
| Composite primary key | Refused at system check |
| GeneratedField, expression db_default | Refused at system check |

## Relationships

| Feature | Status |
| --- | --- |
| ForeignKey, reverse relation | Supported, GSI per FK |
| ManyToManyField | Supported, through table with GSIs |
| select_related | Supported, BatchGetItem |
| prefetch_related | Supported, parallel GSI queries |
| Related traversal filters | Supported, any join depth |
| Cascade, PROTECT, SET_NULL | Supported through Django collector |
| FK integrity | Supported, transactional ConditionCheck, configurable off |
| Unique fields and constraints | Supported, shadow items |
| CheckConstraint | Supported, evaluated client side |

## Aggregation and expressions

| Feature | Status |
| --- | --- |
| Count, Sum, Avg, Min, Max | Supported, in memory with aggregate_max_items cap |
| Group by with values().annotate() | Supported |
| F, Case/When, Coalesce, Cast | Supported |
| Lower, Upper, Length, Abs, Concat, Extract, Now | Supported |
| Other functions | Refused by name |

## Transactions and locking

| Feature | Status |
| --- | --- |
| atomic with buffered writes | Supported, one TransactWriteItems at commit |
| Savepoints | Supported as buffer marks |
| Transaction size | Partial, explicit IntegrityError above 100 items or 4 MB |
| select_for_update plain | Partial, documented no-op read, no pessimistic locking |
| select_for_update nowait, skip_locked, of | Refused explicitly |

## Migrations

| Feature | Status |
| --- | --- |
| migrate from zero, contrib included | Supported |
| Add, remove, rename, alter field | Supported, GSI operations waited to settle |
| Indexes | Supported as GSIs, 20 GSI budget per table |
| inspectdb | Supported |
| RunSQL | Refused, use RunPython |
| Test database creation | Supported by NAME prefix swap |

## Contrib

| Feature | Status |
| --- | --- |
| Auth, users, groups, permissions | Supported, no app swapped |
| Sessions | Supported as a model |
| Content types | Supported |
| Admin | Supported, list, search, filters, forms, inlines |
