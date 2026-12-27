# Test databases

Isolation is a table prefix, not a database.
`create_test_db` swaps `PREFIX_NAME` to `test_<prefix>`
(configurable via `DATABASES[...]["TEST"]["PREFIX_NAME"]`)
and runs `migrate --run-syncdb`; `destroy_test_db`
deletes every prefixed table and restores the prefix.

Rollback isolation works through buffered transactions:
`TestCase` wraps each test in `atomic()` and writes
that never commit are discarded. The honest limit is
the transaction limit itself, 100 items or 4 MB per
test transaction; a test that writes more than that in
one block gets the explicit error instead of silent
partial commits.

`TransactionTestCase` flush empties tables by
scan-delete, including unique shadows and counters.
