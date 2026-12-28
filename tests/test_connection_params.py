"""Connection parameter tests.

Run from the repository root with Django and boto3 installed:

    python -m unittest discover -s tests -v
"""

import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "sample"))

import django
from django.conf import settings

if not settings.configured:
    settings.configure(
        DEBUG=True,
        DATABASES={"default": {"ENGINE": "django_dynamodb"}},
        INSTALLED_APPS=["django.contrib.contenttypes"],
    )
    django.setup()

from django.core.exceptions import ImproperlyConfigured

from django_dynamodb import base as backend_base
from django_dynamodb.base import DatabaseWrapper


def make_wrapper(**overrides):
    settings_dict = {"ENGINE": "django_dynamodb", "PREFIX_NAME": "sample"}
    settings_dict.update(overrides)
    return DatabaseWrapper(settings_dict)


class ConnectionParamsTests(unittest.TestCase):
    def test_params_have_no_credentials(self):
        wrapper = make_wrapper(REGION="us-east-1")
        params = wrapper.get_connection_params()
        self.assertEqual(params, {"region_name": "us-east-1"})
        self.assertNotIn("aws_access_key_id", params)
        self.assertNotIn("aws_secret_access_key", params)

    def test_endpoint_url_is_configurable(self):
        wrapper = make_wrapper(
            REGION="us-east-1", ENDPOINT_URL="http://localhost:8000"
        )
        params = wrapper.get_connection_params()
        self.assertEqual(params["endpoint_url"], "http://localhost:8000")

    def test_options_override_top_level_keys(self):
        wrapper = make_wrapper(
            REGION="us-east-1",
            OPTIONS={
                "region_name": "sa-east-1",
                "endpoint_url": "http://localhost:8000",
                "profile_name": "local",
            },
        )
        params = wrapper.get_connection_params()
        self.assertEqual(
            params,
            {
                "region_name": "sa-east-1",
                "endpoint_url": "http://localhost:8000",
                "profile_name": "local",
            },
        )

    def test_credentials_in_settings_are_refused(self):
        for key in ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY"):
            wrapper = make_wrapper(**{key: "should-not-be-here"})
            with self.assertRaises(ImproperlyConfigured):
                wrapper.get_connection_params()

    def test_new_connection_uses_default_credential_chain(self):
        wrapper = make_wrapper(
            REGION="us-east-1", ENDPOINT_URL="http://localhost:8000"
        )
        session = mock.Mock()
        with mock.patch.object(
            backend_base.boto3, "Session", return_value=session
        ) as session_class:
            wrapper.get_new_connection(wrapper.get_connection_params())
        # Default credential chain: session without profile.
        session_class.assert_called_once_with(profile_name=None)
        session.resource.assert_called_once_with(
            "dynamodb",
            region_name="us-east-1",
            endpoint_url="http://localhost:8000",
        )

    def test_profile_name_uses_a_session(self):
        wrapper = make_wrapper(REGION="us-east-1", PROFILE_NAME="local")
        session = mock.Mock()
        with mock.patch.object(
            backend_base.boto3, "Session", return_value=session
        ) as session_class:
            wrapper.get_new_connection(wrapper.get_connection_params())
        session_class.assert_called_once_with(profile_name="local")
        session.resource.assert_called_once_with(
            "dynamodb", region_name="us-east-1"
        )


if __name__ == "__main__":
    unittest.main()
