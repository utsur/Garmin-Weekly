import datetime
import smtplib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, call, patch

from src.analyzer import WeeklyAnalysis
from src.config import Settings
from src.main import (
    ensure_training_plan,
    main,
    run_pipeline,
    save_outputs,
    send_report_email,
)


def _make_settings(smtp_port: int = 587) -> Settings:
    return Settings(
        garmin_email=None,
        garmin_password=None,
        garmin_token_dir=Path("data/tokens"),
        gemini_api_key="test-key",
        gemini_model="primary-model",
        gemini_fallback_model="fallback-model",
        smtp_host="smtp.example.com",
        smtp_port=smtp_port,
        smtp_user="reports@example.com",
        smtp_password="smtp-password",
        email_to="athlete@example.com",
    )


class MainPipelineTests(unittest.TestCase):
    def _patch_paths(self, root: Path):
        data_dir = root / "data"
        return patch.multiple(
            "src.main",
            DATA_DIR=data_dir,
            PLAN_PATH=data_dir / "trainingsplan.md",
            PLAN_BACKUP_PATH=data_dir / "trainingsplan.md.bak",
            EXAMPLE_PLAN_PATH=data_dir / "trainingsplan.example.md",
            REPORTS_DIR=data_dir / "reports",
        )

    def test_ensure_training_plan_copies_example_when_missing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            example = root / "data" / "trainingsplan.example.md"
            example.parent.mkdir(parents=True)
            example.write_text("## Zielsetzung\n- Beispiel\n", encoding="utf-8")

            with self._patch_paths(root), self.assertLogs("src.main", level="WARNING"):
                ensure_training_plan()

            plan = root / "data" / "trainingsplan.md"
            self.assertEqual(plan.read_text(encoding="utf-8"), "## Zielsetzung\n- Beispiel\n")

    def test_ensure_training_plan_rejects_empty_plan(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            plan = root / "data" / "trainingsplan.md"
            plan.parent.mkdir(parents=True)
            plan.write_text("   \n", encoding="utf-8")

            with self._patch_paths(root):
                with self.assertRaisesRegex(ValueError, "empty"):
                    ensure_training_plan()

    def test_ensure_training_plan_fails_when_both_plans_missing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with self._patch_paths(root):
                with self.assertRaises(FileNotFoundError):
                    ensure_training_plan()

    def test_ensure_training_plan_fails_fast_on_unwritable_directory(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with self._patch_paths(root), patch(
                "src.main.tempfile.TemporaryFile",
                side_effect=PermissionError("read-only"),
            ):
                with self.assertRaises(PermissionError):
                    ensure_training_plan()

    def test_save_outputs_writes_report_backup_and_updated_plan(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            plan = root / "data" / "trainingsplan.md"
            plan.parent.mkdir(parents=True)
            plan.write_text("# Alter Plan", encoding="utf-8")

            with self._patch_paths(root):
                report_path, end_date = save_outputs(
                    garmin_data={"zeitraum": {"start": "2026-12-10", "end": "2026-12-16"}},
                    report_md="# Bericht mit Umlauten äöüß",
                    updated_plan_md="# Neuer Plan",
                )

            self.assertEqual(end_date, "2026-12-16")
            self.assertEqual(report_path, root / "data" / "reports" / "2026-12-16_report.md")
            self.assertEqual(report_path.read_text(encoding="utf-8"), "# Bericht mit Umlauten äöüß")
            self.assertEqual(plan.read_text(encoding="utf-8"), "# Neuer Plan")
            backup = root / "data" / "trainingsplan.md.bak"
            self.assertEqual(backup.read_text(encoding="utf-8"), "# Alter Plan")

    @patch("src.main.smtplib.SMTP")
    def test_send_report_email_uses_starttls_and_utf8_attachments(self, mock_smtp) -> None:
        server = mock_smtp.return_value.__enter__.return_value
        send_report_email(
            end_date="2026-12-16",
            report_md="# Bericht\nÜbersicht",
            updated_plan_md="# Plan\nLauftraining",
            report_filename="2026-12-16_report.md",
            settings=_make_settings(smtp_port=587),
        )

        server.starttls.assert_called_once()
        server.login.assert_called_once_with("reports@example.com", "smtp-password")
        server.send_message.assert_called_once()

        msg = server.send_message.call_args.args[0]
        attachments = list(msg.iter_attachments())
        self.assertEqual(len(attachments), 2)
        self.assertEqual(attachments[0].get_content_type(), "text/markdown")
        self.assertEqual(attachments[0].get_content_charset(), "utf-8")
        self.assertEqual(attachments[0].get_filename(), "2026-12-16_report.md")
        self.assertIn("Übersicht", attachments[0].get_content())
        self.assertEqual(attachments[1].get_filename(), "trainingsplan.md")

    @patch("src.main.smtplib.SMTP_SSL")
    def test_send_report_email_uses_ssl_on_port_465(self, mock_smtp_ssl) -> None:
        server = mock_smtp_ssl.return_value.__enter__.return_value
        send_report_email(
            end_date="2026-12-16",
            report_md="# Bericht",
            updated_plan_md="# Plan",
            report_filename="2026-12-16_report.md",
            settings=_make_settings(smtp_port=465),
        )

        mock_smtp_ssl.assert_called_once()
        server.login.assert_called_once()
        server.send_message.assert_called_once()

    @patch("src.main.time.sleep")
    @patch("src.main._deliver_email")
    def test_send_report_email_retries_transient_errors(
        self, mock_deliver, mock_sleep
    ) -> None:
        mock_deliver.side_effect = [OSError("network"), smtplib.SMTPServerDisconnected(), None]

        with self.assertLogs("src.main", level="WARNING"):
            send_report_email(
                end_date="2026-12-16",
                report_md="# Bericht",
                updated_plan_md="# Plan",
                report_filename="2026-12-16_report.md",
                settings=_make_settings(),
            )

        self.assertEqual(mock_deliver.call_count, 3)
        self.assertEqual(mock_sleep.call_args_list, [call(5), call(10)])

    @patch("src.main.time.sleep")
    @patch("src.main._deliver_email")
    def test_send_report_email_does_not_retry_auth_error(
        self, mock_deliver, mock_sleep
    ) -> None:
        mock_deliver.side_effect = smtplib.SMTPAuthenticationError(535, b"Bad credentials")

        with self.assertRaises(smtplib.SMTPAuthenticationError):
            send_report_email(
                end_date="2026-12-16",
                report_md="# Bericht",
                updated_plan_md="# Plan",
                report_filename="2026-12-16_report.md",
                settings=_make_settings(),
            )

        mock_sleep.assert_not_called()
        self.assertEqual(mock_deliver.call_count, 1)

    @patch("src.main.send_report_email", side_effect=OSError("smtp down"))
    @patch("src.main.analyze_week")
    @patch("src.main.get_weekly_data")
    @patch("src.main.init_garmin_client", return_value=MagicMock())
    def test_run_pipeline_saves_outputs_before_sending_email(
        self, _mock_init, mock_get_data, mock_analyze, _mock_send
    ) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            plan = root / "data" / "trainingsplan.md"
            plan.parent.mkdir(parents=True)
            plan.write_text("# Alter Plan", encoding="utf-8")

            mock_get_data.return_value = {
                "zeitraum": {"start": "2026-12-10", "end": "2026-12-16"},
                "activities": [],
                "tageswerte": [],
            }
            mock_analyze.return_value = WeeklyAnalysis(
                report_markdown="# Bericht",
                updated_plan_markdown="# Neuer Plan",
            )

            with self._patch_paths(root):
                with self.assertRaises(OSError):
                    run_pipeline(_make_settings(), run_date=datetime.date(2026, 12, 16))

            report = root / "data" / "reports" / "2026-12-16_report.md"
            self.assertTrue(report.exists())
            self.assertEqual(plan.read_text(encoding="utf-8"), "# Neuer Plan")

    @patch("src.main.send_report_email")
    @patch("src.main.analyze_week")
    @patch("src.main.get_weekly_data")
    @patch("src.main.init_garmin_client", return_value=MagicMock())
    def test_rerun_after_smtp_failure_uses_backup_and_preserves_original_plan(
        self, _mock_init, mock_get_data, mock_analyze, mock_send
    ) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            plan = root / "data" / "trainingsplan.md"
            backup = root / "data" / "trainingsplan.md.bak"
            plan.parent.mkdir(parents=True)
            plan.write_text("# Ursprungsplan Woche 1", encoding="utf-8")

            mock_get_data.return_value = {
                "zeitraum": {"start": "2026-12-10", "end": "2026-12-16"},
                "activities": [],
                "tageswerte": [],
            }
            mock_analyze.side_effect = [
                WeeklyAnalysis(
                    report_markdown="# Bericht Versuch 1",
                    updated_plan_markdown="# Plan Woche 2",
                ),
                WeeklyAnalysis(
                    report_markdown="# Bericht Versuch 2",
                    updated_plan_markdown="# Plan Woche 2 (Rerun)",
                ),
            ]
            mock_send.side_effect = [OSError("smtp down"), None]

            with self._patch_paths(root):
                with self.assertRaises(OSError):
                    run_pipeline(_make_settings(), run_date=datetime.date(2026, 12, 16))
                run_pipeline(_make_settings(), run_date=datetime.date(2026, 12, 16))

            self.assertEqual(mock_analyze.call_args_list[0].args[1], "# Ursprungsplan Woche 1")
            self.assertEqual(mock_analyze.call_args_list[1].args[1], "# Ursprungsplan Woche 1")
            self.assertEqual(backup.read_text(encoding="utf-8"), "# Ursprungsplan Woche 1")
            self.assertEqual(plan.read_text(encoding="utf-8"), "# Plan Woche 2 (Rerun)")

    def test_save_outputs_rejects_non_iso_end_date(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with self._patch_paths(root):
                with self.assertRaises(ValueError):
                    save_outputs(
                        garmin_data={"zeitraum": {"end": "../escape"}},
                        report_md="# Bericht",
                        updated_plan_md="# Plan",
                    )

    @patch.dict("os.environ", {"SMTP_PASSWORD": "super-secret-value"}, clear=False)
    @patch("src.main.load_settings", side_effect=RuntimeError("Auth failed for super-secret-value"))
    def test_main_redacts_secrets_from_error_logs(self, _mock_settings) -> None:
        with self.assertLogs("src.main", level="ERROR") as captured:
            self.assertEqual(main(), 1)
        joined = "\n".join(captured.output)
        self.assertNotIn("super-secret-value", joined)
        self.assertIn("[REDACTED]", joined)

    @patch("src.main.run_pipeline")
    @patch("src.main.load_settings", return_value=_make_settings())
    def test_main_returns_zero_on_success(self, _mock_settings, _mock_run) -> None:
        self.assertEqual(main(), 0)

    @patch("src.main.load_settings", side_effect=ValueError("missing env"))
    def test_main_returns_one_on_failure(self, _mock_settings) -> None:
        with self.assertLogs("src.main", level="ERROR"):
            self.assertEqual(main(), 1)


if __name__ == "__main__":
    unittest.main()
