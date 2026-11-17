import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch


MODULE_PATH = Path(__file__).resolve().parents[2] / "deploy" / "rds_migrate.py"
SPEC = importlib.util.spec_from_file_location("rds_migrate", MODULE_PATH)
migration = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(migration)


class MigrationSafetyTests(unittest.IsolatedAsyncioTestCase):
    async def test_restore_refuses_nonempty_target(self):
        """복원 대상에 테이블이 존재하면 기존 데이터를 덮어쓰지 않고 중단하는지 확인합니다."""
        connection = AsyncMock()
        connection.fetchval.return_value = 1
        with (
            patch.object(migration, "read_target", return_value=(object(), object())),
            patch.object(migration, "connect", return_value=connection),
            patch.object(migration.subprocess, "run") as run,
        ):
            with self.assertRaisesRegex(RuntimeError, "not empty"):
                await migration.restore(Path("backup.dump"), Path("target.env"))
        run.assert_not_called()
        connection.close.assert_awaited_once()

    async def test_verify_detects_changed_data_even_when_row_counts_match(self):
        """행 수가 같아도 데이터 해시가 다르면 RDS 검증을 실패로 기록하는지 확인합니다."""
        source_url = migration.make_url("postgresql+asyncpg://user:password@localhost/source")
        target_url = migration.make_url("postgresql+asyncpg://user:password@target.example/target")
        source = AsyncMock()
        target = AsyncMock()
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "result.json"
            with (
                patch.object(migration, "dotenv_values", return_value={"DATABASE_URL": source_url.render_as_string(hide_password=False)}),
                patch.object(migration, "read_target", return_value=(target_url, Path("ca.pem"))),
                patch.object(migration, "connect", side_effect=[source, target]),
                patch.object(migration, "snapshot", side_effect=[{"videos": {"rows": 1, "sha256": "original"}}, {"videos": {"rows": 1, "sha256": "changed"}}]),
            ):
                with self.assertRaisesRegex(RuntimeError, "differ"):
                    await migration.verify(Path("source.env"), Path("target.env"), output)
            report = json.loads(output.read_text())
            self.assertFalse(report["matched"])
            self.assertFalse(report["tables"]["videos"]["matched"])
        source.close.assert_awaited_once()
        target.close.assert_awaited_once()

    async def test_failed_verification_does_not_change_active_environment(self):
        """이전 검증에 실패하면 현재 DB 연결 설정을 변경하지 않는지 확인합니다."""
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / ".env"
            original = "DATABASE_URL=original\nOPENAI_API_KEY=keep-original\n"
            source.write_text(original)
            with patch.object(migration, "verify", side_effect=RuntimeError("verification failed")):
                with self.assertRaisesRegex(RuntimeError, "verification failed"):
                    await migration.activate(source, Path("target.env"), Path(directory) / "report.json")
            self.assertEqual(source.read_text(), original)

    async def test_activation_backs_up_and_preserves_other_settings(self):
        """DB 연결을 전환할 때 기존 설정을 백업하고 다른 서비스의 환경변수를 유지하는지 확인합니다."""
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            source = base / ".env"
            original = "DATABASE_URL=original\nOPENAI_API_KEY=keep-original\n"
            source.write_text(original)
            with (
                patch.object(migration, "verify", return_value=None),
                patch.object(migration, "dotenv_values", return_value={"DATABASE_URL": "target", "DATABASE_SSL_CA": "/ca.pem"}),
            ):
                await migration.activate(source, base / "target.env", base / "report.json")
            result = source.read_text()
            self.assertIn("DATABASE_URL='target'", result)
            self.assertIn("DATABASE_SSL_CA='/ca.pem'", result)
            self.assertIn("OPENAI_API_KEY=keep-original", result)
            backup = next(base.glob("local-env-before-rds-*"))
            self.assertEqual(backup.read_text(), original)
            self.assertEqual(backup.stat().st_mode & 0o777, 0o600)
            self.assertEqual(source.stat().st_mode & 0o777, 0o600)
