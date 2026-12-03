"""环境变量加载与启动强校验单元测试。"""

from __future__ import annotations

from pathlib import Path
import sys
import tempfile
import unittest

# 确保可直接通过 python -m unittest discover -s services/pipeline/tests 运行
PIPELINE_ROOT = Path(__file__).resolve().parents[1]
if str(PIPELINE_ROOT) not in sys.path:
    sys.path.insert(0, str(PIPELINE_ROOT))

from app.config import (  # noqa: E402
    REQUIRED_ENV_VARS,
    MissingEnvError,
    load_settings,
    mask_database_url,
    mask_secret,
    reload_runtime_env,
)


class ConfigValidationTests(unittest.TestCase):
    """验证必填环境变量校验、优先级与脱敏逻辑。"""

    def test_raises_when_all_required_vars_missing_or_empty(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            env_file = Path(tmp_dir) / ".env"
            env_file.write_text(
                "\n".join(
                    [
                        "HITHINK_FINANCE_API_KEY=",
                        "IFIND_MCP_KEY=   ",
                        "LLM_API_KEY=# inline comment only",
                        "LLM_BASE_URL=",
                        "LLM_MODEL=   ",
                        "DATABASE_URL=",
                    ]
                ),
                encoding="utf-8",
            )

            with self.assertRaises(MissingEnvError) as ctx:
                load_settings(env_file=env_file, environ={})

            self.assertEqual(ctx.exception.missing_vars, list(REQUIRED_ENV_VARS))
            error_msg = str(ctx.exception)
            for name in REQUIRED_ENV_VARS:
                self.assertIn(name, error_msg)

    def test_raises_listing_only_missing_subset(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            env_file = Path(tmp_dir) / ".env"
            env_file.write_text(
                "\n".join(
                    [
                        "HITHINK_FINANCE_API_KEY=ht_key_1234567890",
                        "IFIND_MCP_KEY=",
                        "LLM_API_KEY=demo-test-abcdef123456",
                        "LLM_BASE_URL=https://api.deepseek.com",
                        "LLM_MODEL=",
                        "DATABASE_URL=",
                    ]
                ),
                encoding="utf-8",
            )

            with self.assertRaises(MissingEnvError) as ctx:
                load_settings(env_file=env_file, environ={})

            self.assertEqual(
                ctx.exception.missing_vars,
                ["IFIND_MCP_KEY", "LLM_MODEL", "DATABASE_URL"],
            )
            self.assertNotIn("HITHINK_FINANCE_API_KEY", ctx.exception.missing_vars)
            self.assertNotIn("LLM_API_KEY", ctx.exception.missing_vars)
            self.assertNotIn("LLM_BASE_URL", ctx.exception.missing_vars)

    def test_loads_successfully_from_dotenv(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            env_file = Path(tmp_dir) / ".env"
            env_file.write_text(
                "\n".join(
                    [
                        "# comment line",
                        "HITHINK_FINANCE_API_KEY=ht_live_secret_value_01",
                        'IFIND_MCP_KEY="ifind_mcp_secret_value_02"',
                        "export LLM_API_KEY='llm_secret_value_03'",
                        "LLM_BASE_URL=https://api.deepseek.com # official",
                        "LLM_MODEL=deepseek-chat",
                        "DATABASE_URL=postgresql://user:supersecret@localhost:5432/event_ledger # local",
                    ]
                ),
                encoding="utf-8",
            )

            settings = load_settings(env_file=env_file, environ={})
            self.assertEqual(settings.hithink_finance_api_key, "ht_live_secret_value_01")
            self.assertEqual(settings.ifind_mcp_key, "ifind_mcp_secret_value_02")
            self.assertEqual(settings.llm_api_key, "llm_secret_value_03")
            self.assertEqual(settings.llm_base_url, "https://api.deepseek.com")
            self.assertEqual(settings.llm_model, "deepseek-chat")
            self.assertEqual(
                settings.database_url,
                "postgresql://user:supersecret@localhost:5432/event_ledger",
            )

    def test_process_environ_overrides_dotenv(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            env_file = Path(tmp_dir) / ".env"
            env_file.write_text(
                "\n".join(
                    [
                        "HITHINK_FINANCE_API_KEY=file_ht_key_12345",
                        "IFIND_MCP_KEY=file_ifind_key_12345",
                        "LLM_API_KEY=file_llm_key_12345",
                        "LLM_BASE_URL=https://api.deepseek.com",
                        "LLM_MODEL=deepseek-chat",
                        "DATABASE_URL=postgresql://u:p@localhost:5432/db1",
                    ]
                ),
                encoding="utf-8",
            )

            settings = load_settings(
                env_file=env_file,
                environ={"LLM_API_KEY": "env_override_llm_key_999"},
            )
            self.assertEqual(settings.llm_api_key, "env_override_llm_key_999")
            self.assertEqual(settings.llm_base_url, "https://api.deepseek.com")
            self.assertEqual(settings.llm_model, "deepseek-chat")
            self.assertEqual(settings.hithink_finance_api_key, "file_ht_key_12345")

    def test_masking_hides_secrets_and_db_password(self) -> None:
        masked = mask_secret("demo-1234567890abcdef")
        self.assertNotIn("1234567890", masked)
        self.assertTrue(masked.startswith("demo..."))

        masked_db = mask_database_url("postgresql://admin:MySecretPass!@db.example.com:5432/ledger")
        self.assertNotIn("MySecretPass!", masked_db)
        self.assertIn("admin:***@db.example.com:5432/ledger", masked_db)

    def test_mask_database_url_handles_bracketed_password_without_leaking(self) -> None:
        malformed = "postgresql://postgres:[SecretPass123]@db.example.com:5432/postgres"
        masked = mask_database_url(malformed)
        self.assertEqual(masked, "<invalid-database-url>")
        self.assertNotIn("SecretPass123", masked)

    def test_reload_runtime_env_updates_and_clears_without_touching_real_env(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            env_file = Path(tmp_dir) / ".env"
            env_file.write_text(
                "\n".join(
                    [
                        "HITHINK_FINANCE_API_KEY=ht_tmp_key_01",
                        "IFIND_MCP_KEY=ifind_tmp_key_02",
                        "LLM_API_KEY=llm_tmp_key_03",
                        "LLM_BASE_URL=https://custom.llm.local/v1",
                        "LLM_MODEL=custom-model-v1",
                        "DATABASE_URL=postgresql://u:p@localhost:5432/db1",
                        "FUYAO_BASE_URL=https://custom.fuyao.local",
                        "IFIND_MCP_URL=https://custom.ifind.local/mcp",
                        "FAULT_PROFILE=",
                    ]
                ),
                encoding="utf-8",
            )
            fake_env: dict[str, str] = {
                "FAULT_PROFILE": "LLM_TIMEOUT",
                "LLM_MODEL": "old-model",
                "UNRELATED_SYSTEM_VAR": "keep-me",
            }
            summary = reload_runtime_env(env_file=env_file, environ=fake_env)
            self.assertEqual(fake_env["LLM_MODEL"], "custom-model-v1")
            self.assertEqual(fake_env["FUYAO_BASE_URL"], "https://custom.fuyao.local")
            self.assertEqual(fake_env["IFIND_MCP_URL"], "https://custom.ifind.local/mcp")
            self.assertNotIn("FAULT_PROFILE", fake_env)
            self.assertEqual(fake_env["UNRELATED_SYSTEM_VAR"], "keep-me")
            self.assertNotIn("ht_tmp_key_01", summary["HITHINK_FINANCE_API_KEY"])

            s = load_settings(env_file=env_file, environ=fake_env)
            self.assertEqual(s.fuyao_base_url, "https://custom.fuyao.local")
            self.assertEqual(s.ifind_mcp_url, "https://custom.ifind.local/mcp")


if __name__ == "__main__":
    unittest.main()
