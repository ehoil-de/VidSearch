import os
import tempfile
import unittest
from pathlib import Path

from dotenv import dotenv_values, set_key

from deploy.aws_runtime import runtime_values, write_runtime


class RuntimeConfigurationTests(unittest.TestCase):
    def values(self):
        return {
            "DATABASE_URL": "postgresql+asyncpg://vidsearch_app:test@db.example/vidsearch_db",
            "DATABASE_SSL_CA": "/local/ca.pem", "FRONTEND_URL": "http://localhost:5173",
            "MEDIA_STORAGE": "s3", "TASK_QUEUE": "sqs", "AWS_REGION": "ap-southeast-2",
            "S3_BUCKET": "bucket", "SQS_QUEUE_URL": "https://queue.example/test",
            "OPENAI_API_KEY": "test-api-key", "AWS_PROFILE": "local-profile",
            "AWS_ACCESS_KEY_ID": "local-access", "AWS_SECRET_ACCESS_KEY": "local-secret",
            "AWS_SESSION_TOKEN": "local-session", "POSTGRES_PASSWORD": "admin-password",
        }

    def test_only_application_settings_are_exported(self):
        """EC2 설정에 앱 키만 포함하고 로컬 AWS 자격 증명·프로필·관리자 비밀번호를 제외하는지 확인합니다."""
        values = runtime_values(self.values(), "test-release")
        self.assertEqual(values["OPENAI_API_KEY"], "test-api-key")
        self.assertEqual(values["DATABASE_SSL_CA"], "/run/certs/rds-ca.pem")
        self.assertEqual(values["BACKEND_IMAGE"], "vidsearch-backend:test-release")
        for key in ("AWS_PROFILE", "AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN", "POSTGRES_PASSWORD"):
            self.assertNotIn(key, values)

    def test_database_admin_cannot_be_used_as_runtime_account(self):
        """DB 관리자 연결을 API·Worker의 상시 실행 계정으로 배포하지 못하게 차단하는지 확인합니다."""
        values = self.values()
        values["DATABASE_URL"] = "postgresql+asyncpg://vidsearch_admin:secret@db.example/vidsearch_db"
        with self.assertRaisesRegex(ValueError, "vidsearch_app"):
            runtime_values(values, "release")

    def test_configuration_matches_sydney_sqs_demo(self):
        """잘못된 리전·로컬 저장·BackgroundTasks·시연 주소는 배포 전에 차단하는지 확인합니다."""
        for key, value in (("AWS_REGION", "ap-northeast-2"), ("MEDIA_STORAGE", "local"), ("TASK_QUEUE", "background"), ("FRONTEND_URL", "http://example.com")):
            with self.subTest(key=key), self.assertRaises(ValueError):
                runtime_values({**self.values(), key: value}, "release")

    def test_runtime_file_is_private_and_preserves_literal_secret_characters(self):
        """런타임 파일이 0600 권한으로 생성되고 특수문자가 있는 앱 설정을 그대로 보존하는지 확인합니다."""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            ca = root / "ca.pem"
            ca.write_text("test-ca")
            source, output = root / ".env", root / "runtime.env"
            source.touch(mode=0o600)
            for key, value in {**self.values(), "DATABASE_SSL_CA": str(ca), "OPENAI_API_KEY": "test$literal'quote"}.items():
                set_key(source, key, value)
            self.assertEqual(write_runtime(source, output, "release"), ca)
            self.assertEqual(os.stat(output).st_mode & 0o777, 0o600)
            self.assertEqual(dotenv_values(output)["OPENAI_API_KEY"], "test$literal'quote")
