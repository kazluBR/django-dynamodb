# Limitations

Declared limits, with explicit refusals instead of silent breakage:

- Transactions: one TransactWriteItems per atomic block, at most
  100 items and 4 MB. Foreign key checks and unique shadows count
  toward the limit. Slice large bulk work by hand with batch_size.
- No pessimistic locking. select_for_update() is a no-op read;
  nowait, skip_locked and of= refuse. Use conditional writes with a
  version field.
- Text search scans. Contains and icontains have no index that
  resolves them; design a search index or use an external service.
- Aggregation runs in memory over the fetched set, capped by
  AGGREGATE_MAX_ITEMS.
- Exists subqueries, RawSQL and extra() are not supported and
  refuse explicitly.
- GSI reads are eventually consistent, always. consistent_read
  applies to base tables only and doubles read cost.
- Provisioning is slow on real AWS: table and GSI creation is
  asynchronous and migrate waits for indexes to settle, minutes
  for a full contrib schema.
- Composite primary keys, generated fields and expression defaults
  are refused at system check time.
