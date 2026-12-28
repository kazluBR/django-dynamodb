# Locking

**There is no pessimistic locking.** DynamoDB has no
row locks, and this backend does not simulate them.

Plain `select_for_update()` is accepted as a documented
no-op read, because Django's own `update_or_create`
calls it internally without consulting
`has_select_for_update`, and refusing it would break
common API for no benefit. Code that relies on the lock
for correctness must use the optimistic pattern below
instead; the no-op provides no protection against
concurrent writers.

The variants `nowait`, `skip_locked` and `of` refuse
explicitly with `NotSupportedError`, because their
semantics cannot degrade to a plain read without
lying about what happened.

## Optimistic locking pattern

Add a version field to the model and make every update
conditional on the version you read:

```python
class Account(models.Model):
    balance = models.IntegerField()
    version = models.IntegerField(default=0)


def debit(account, amount):
    updated = Account.objects.filter(
        pk=account.pk, version=account.version
    ).update(
        balance=account.balance - amount,
        version=account.version + 1,
    )
    if not updated:
        raise ConcurrentUpdate("account changed underneath")
```

The queryset update resolves matching items first and
writes each one; a concurrent writer that bumped the
version between your read and your update makes the
filter match nothing, and `updated == 0` tells you to
retry with fresh state. Inside `atomic()` the writes
flush as one transaction, so multi-object optimistic
updates commit or fail together within the transaction
limits documented for Task 3.1.

The backend does not manage a version field for you:
which field versions a model, and what a conflict means
for the application, are application decisions.
