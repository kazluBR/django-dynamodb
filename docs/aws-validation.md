# Real AWS validation (Task 6.3)

Run against a staging account with a disposable table
prefix, then delete every created table and check the
cost. PowerShell, from the repository root:

```powershell
git checkout feature/6.3-aws-validation
aws sso login --profile staging
$env:AWS_PROFILE = "staging"
$env:AWS_REGION = "us-east-1"
Remove-Item Env:DYNAMODB_ENDPOINT_URL -ErrorAction SilentlyContinue
python -m pip install -e .
cd sample
$env:DJANGO_SETTINGS_MODULE = "sample.settings"
# Disposable prefix via environment is not wired in
# settings; edit PREFIX_NAME temporarily or accept the
# sample_ prefix in a staging account with no sample
# tables yet. Check first:
aws dynamodb list-tables --profile staging --region us-east-1 `
  --query "TableNames[?starts_with(@, 'sample_')]"
python manage.py migrate
python manage.py seed_bookstore
python manage.py createsuperuser
python manage.py runserver
```

Validate in the browser: catalog, search, category
filter, login, order creation, my orders, Admin
changelists and edits. Watch for eventual consistency
on GSI reads right after writes and for scan warnings
only on filtered queries.

Cleanup, deleting every sample_ table:

```powershell
aws dynamodb list-tables --profile staging --region us-east-1 `
  --query "TableNames[?starts_with(@, 'sample_')]" --output text
# For each table name returned:
aws dynamodb delete-table --profile staging --region us-east-1 `
  --table-name <name>
aws dynamodb list-tables --profile staging --region us-east-1 `
  --query "TableNames[?starts_with(@, 'sample_')]"
```

Cost check: on-demand tables with a handful of items
cost cents; confirm in Cost Explorer filtered by
DynamoDB for the validation day, and record the number
in the validation report.
