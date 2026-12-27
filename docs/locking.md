# Locking

`select_for_update()` is refused explicitly with
`NotSupportedError`. This is the final behavior, not a
temporary gap: DynamoDB has no pessimistic row locking,
and silently ignoring the call would break the contract
code relies on. The variants `nowait`, `skip_locked`
and `of` refuse the same way.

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
