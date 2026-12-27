# Admin smoke test report (Task 2.5)

Date: 2026-12-27. Evidence for the post-MVP decision gate,
not a promise of supported Admin.

## Setup

Contrib tables provisioned by hand following backend
conventions: one prefixed table per model, a GSI per
foreign key, the unique shadow table and the counter
table. Content types created explicitly, as post_migrate
would. No ModelAdmin, auth, sessions or contenttypes
changes. Contrib models use integer PKs through the
atomic counter; the example models keep theirs.

## What passed

Driven through the real Admin with the test client:

- Superuser login and logout, session created, read,
  updated and deleted by the sessions app.
- Admin index.
- Changelist with list_display, search (icontains) and
  FK filter registered.
- Add object through the form, including FK choice.
- Edit object through the form.
- Delete through the confirmation screen.
- LogEntry records written for add, change and delete.

## What had to be fixed to get here

- Datetime/date/time adaptation: stored as ISO 8601
  strings, parsed back on read. Without it, creating a
  user failed at the boto3 serializer.
- Ordering by `pk`: the Admin orders changelists by pk;
  the compiler now resolves the alias.

## Concessions and open costs

- `atomic()` is still not transactional; Admin flows
  worked because each write is individually conditional,
  not because multi-write flows are atomic. Phase 3.
- Changelist queries Scan unless filtered by an indexed
  FK; the scan warning logs each one. Cost grows with
  table size, as documented.
- Schema provisioning is manual until Phase 4
  migrations; permissions are created by post_migrate
  in real projects and were not needed for a superuser.
- Autocomplete fields were not exercised.

## Reading for the gate

The basic Admin works on DynamoDB without swapping any
contrib app and without concessions that break the
transparency proposal. The remaining gaps are the ones
already planned: transactions, migrations/introspection,
and scan cost guardrails.
