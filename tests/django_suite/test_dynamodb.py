import os
DATABASES = {
    "default": {
        "ENGINE": "django_dynamodb",
        "PREFIX_NAME": "suite",
        "REGION": "us-east-1",
        "ENDPOINT_URL": os.environ.get("DYNAMODB_ENDPOINT_URL", "http://localhost:5000"),
    },
    "other": {
        "ENGINE": "django_dynamodb",
        "PREFIX_NAME": "suiteother",
        "REGION": "us-east-1",
        "ENDPOINT_URL": os.environ.get("DYNAMODB_ENDPOINT_URL", "http://localhost:5000"),
    },
}
SECRET_KEY = "django_tests_secret_key"
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
USE_TZ = False
