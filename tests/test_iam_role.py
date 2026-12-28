import unittest
from unittest.mock import MagicMock, patch

try:
    import test_compiler_spike as spike
except ImportError:
    from tests import test_compiler_spike as spike

from django.db import connection


class IamRoleTests(unittest.TestCase):
    def tearDown(self):
        # Do not leak the assume-role session into other tests.
        if hasattr(connection, "_session"):
            del connection._session
        connection.close()
    def _params(self, options):
        original = connection.settings_dict.get("OPTIONS")
        connection.settings_dict["OPTIONS"] = options
        try:
            return connection.get_connection_params()
        finally:
            connection.settings_dict["OPTIONS"] = original

    def test_role_options_flow_into_params(self):
        params = self._params({
            "role_arn": "arn:aws:iam::123456789012:role/app",
            "role_session_name": "svc",
            "external_id": "ext-1",
            "duration_seconds": 1800,
            "profile_name": "source",
        })
        self.assertEqual(
            params["role_arn"], "arn:aws:iam::123456789012:role/app"
        )
        self.assertEqual(params["profile_name"], "source")
        self.assertEqual(params["duration_seconds"], 1800)

    def test_assume_role_wires_refreshable_credentials(self):
        params = self._params({
            "role_arn": "arn:aws:iam::123456789012:role/app",
            "external_id": "ext-1",
        })
        with patch(
            "botocore.credentials.AssumeRoleCredentialFetcher"
        ) as fetcher_cls:
            session = connection._boto_session(dict(params))
        fetcher_cls.assert_called_once()
        kwargs = fetcher_cls.call_args.kwargs
        self.assertEqual(
            kwargs["role_arn"], "arn:aws:iam::123456789012:role/app"
        )
        self.assertEqual(kwargs["extra_args"]["ExternalId"], "ext-1")
        credentials = session._session._credentials
        self.assertEqual(credentials.method, "assume-role")

    def test_no_role_keeps_default_chain(self):
        params = self._params({})
        session = connection._boto_session(dict(params))
        self.assertIsNotNone(session)

    def test_transact_client_shares_session(self):
        params = self._params({
            "role_arn": "arn:aws:iam::123456789012:role/app",
        })
        with patch(
            "botocore.credentials.AssumeRoleCredentialFetcher"
        ):
            connection._boto_session(dict(params))
        client = connection.transact_client()
        self.assertEqual(client.meta.service_model.service_name, "dynamodb")
