import os
import ssl
import unittest
from unittest.mock import patch

from backend.db.connection import CONNECT_TIMEOUT, database_connect_args


class DatabaseConnectionTests(unittest.TestCase):
    def test_local_connection_sets_only_connect_timeout(self):
        """CA 파일을 지정하지 않으면 SSL 없이 연결 타임아웃만 설정하는지 확인합니다."""
        with patch.dict(os.environ, {"DATABASE_SSL_CA": ""}):
            self.assertEqual(database_connect_args(), {"timeout": CONNECT_TIMEOUT})

    def test_rds_connection_uses_certificate_and_hostname_verification(self):
        """RDS 연결은 지정한 CA로 인증서와 서버 호스트 이름을 검증하는지 확인합니다."""
        context = ssl.create_default_context()
        with (
            patch.dict(os.environ, {"DATABASE_SSL_CA": "/certificates/rds.pem"}),
            patch("backend.db.connection.ssl.create_default_context", return_value=context) as create_context,
        ):
            self.assertIs(database_connect_args()["ssl"], context)
            create_context.assert_called_once_with(cafile="/certificates/rds.pem")
        self.assertTrue(context.check_hostname)
        self.assertEqual(context.verify_mode, ssl.CERT_REQUIRED)

    def test_missing_ca_file_does_not_disable_certificate_verification(self):
        """CA 파일이 잘못 지정되면 인증서 검증을 해제하지 않고 연결 설정에 실패하는지 확인합니다."""
        with patch.dict(os.environ, {"DATABASE_SSL_CA": "/nonexistent/vidsearch-rds-ca.pem"}):
            with self.assertRaises(FileNotFoundError):
                database_connect_args()
