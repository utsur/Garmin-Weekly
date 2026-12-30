import os
import unittest
from unittest.mock import patch

from src.config import PROJECT_ROOT, load_settings

VALID_ENV = {
    "GARMIN_EMAIL": "athlete@example.com",
    "GARMIN_PASSWORD": "garmin-password",
    "GEMINI_API_KEY": "google-api-key",
    "GEMINI_MODEL": "model-from-ai-studio",
    "SMTP_HOST": "smtp.example.com",
    "SMTP_USER": "reports@example.com",
    "SMTP_PASSWORD": "smtp-password",
}


class LoadSettingsTests(unittest.TestCase):
    def test_loads_required_settings_and_defaults(self) -> None:
        with patch.dict(os.environ, VALID_ENV, clear=True):
            settings = load_settings()
        self.assertEqual(settings.smtp_port, 587)
        self.assertEqual(settings.email_to, "reports@example.com")
        self.assertEqual(settings.garmin_token_dir, PROJECT_ROOT / "data/tokens")
        self.assertIsNone(settings.gemini_fallback_model)

    def test_allows_missing_garmin_credentials_for_token_auth(self) -> None:
        env = {k: v for k, v in VALID_ENV.items() if not k.startswith("GARMIN_")}
        with patch.dict(os.environ, env, clear=True):
            settings = load_settings()
        self.assertIsNone(settings.garmin_email)
        self.assertIsNone(settings.garmin_password)

    def test_empty_smtp_port_uses_default(self) -> None:
        with patch.dict(os.environ, {**VALID_ENV, "SMTP_PORT": ""}, clear=True):
            settings = load_settings()
        self.assertEqual(settings.smtp_port, 587)

    def test_reports_all_missing_required_settings(self) -> None:
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaisesRegex(ValueError, "GEMINI_API_KEY.*SMTP_PASSWORD"):
                load_settings()

    def test_rejects_invalid_smtp_port(self) -> None:
        for invalid_port in ("invalid", "0", "70000"):
            with self.subTest(port=invalid_port):
                with patch.dict(
                    os.environ, {**VALID_ENV, "SMTP_PORT": invalid_port}, clear=True
                ):
                    with self.assertRaisesRegex(ValueError, "SMTP_PORT"):
                        load_settings()

    def test_hides_secrets_in_settings_repr(self) -> None:
        with patch.dict(os.environ, VALID_ENV, clear=True):
            settings = load_settings()
        rendered = repr(settings)
        self.assertNotIn("garmin-password", rendered)
        self.assertNotIn("google-api-key", rendered)
        self.assertNotIn("smtp-password", rendered)

    def test_rejects_partial_garmin_credentials(self) -> None:
        only_email = {k: v for k, v in VALID_ENV.items() if k != "GARMIN_PASSWORD"}
        with patch.dict(os.environ, only_email, clear=True):
            with self.assertRaisesRegex(ValueError, "GARMIN_EMAIL and GARMIN_PASSWORD"):
                load_settings()

    def test_rejects_invalid_email_to_or_header_control_chars(self) -> None:
        for bad_email in ("not-an-email", "a@b.com\r\nBcc:evil@example.com"):
            with self.subTest(email_to=bad_email):
                with patch.dict(
                    os.environ, {**VALID_ENV, "EMAIL_TO": bad_email}, clear=True
                ):
                    with self.assertRaises(ValueError):
                        load_settings()


if __name__ == "__main__":
    unittest.main()
