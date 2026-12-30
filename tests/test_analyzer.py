from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import call, patch

from google.genai.errors import APIError
from pydantic import ValidationError

from src.analyzer import WeeklyAnalysis, analyze_week
from src.config import Settings


class FakeAPIError(APIError):
    def __init__(self, code: int) -> None:
        Exception.__init__(self, f"HTTP {code}")
        self.code = code


def _make_settings(fallback: str | None = "fallback-model") -> Settings:
    return Settings(
        garmin_email=None,
        garmin_password=None,
        garmin_token_dir=Path("data/tokens"),
        gemini_api_key="test-key",
        gemini_model="primary-model",
        gemini_fallback_model=fallback,
        smtp_host="smtp.example.com",
        smtp_port=587,
        smtp_user="reports@example.com",
        smtp_password="smtp-password",
        email_to="you@example.com",
    )


class WeeklyAnalysisTests(unittest.TestCase):
    def test_rejects_empty_generated_documents(self) -> None:
        with self.assertRaises(ValidationError):
            WeeklyAnalysis(report_markdown=" ", updated_plan_markdown="Plan")
        with self.assertRaises(ValidationError):
            WeeklyAnalysis(report_markdown="Report", updated_plan_markdown=" ")

    @patch("src.analyzer.time.sleep")
    @patch("src.analyzer.genai.Client")
    def test_retries_and_switches_to_fallback_without_final_sleep(
        self, mock_client_cls, mock_sleep
    ) -> None:
        expected = WeeklyAnalysis(
            report_markdown="# Bericht",
            updated_plan_markdown="# Plan",
        )
        mock_generate = mock_client_cls.return_value.models.generate_content
        mock_generate.side_effect = [
            FakeAPIError(503),
            FakeAPIError(503),
            FakeAPIError(503),
            SimpleNamespace(parsed=expected, text=None),
        ]

        with self.assertLogs("src.analyzer", level="WARNING"):
            result = analyze_week({"zeitraum": {}}, "# Plan", _make_settings())

        self.assertEqual(result, expected)
        self.assertEqual(mock_sleep.call_args_list, [call(10), call(20)])
        called_models = [c.kwargs["model"] for c in mock_generate.call_args_list]
        self.assertEqual(
            called_models,
            ["primary-model", "primary-model", "primary-model", "fallback-model"],
        )

    @patch("src.analyzer.time.sleep")
    @patch("src.analyzer.genai.Client")
    def test_does_not_retry_non_transient_api_errors(
        self, mock_client_cls, mock_sleep
    ) -> None:
        mock_generate = mock_client_cls.return_value.models.generate_content
        mock_generate.side_effect = FakeAPIError(400)

        with self.assertRaises(APIError):
            analyze_week({"zeitraum": {}}, "# Plan", _make_settings())

        mock_sleep.assert_not_called()
        self.assertEqual(mock_generate.call_count, 1)

    @patch("src.analyzer.time.sleep")
    @patch("src.analyzer.genai.Client")
    def test_falls_back_on_empty_or_invalid_model_output(
        self, mock_client_cls, mock_sleep
    ) -> None:
        expected = WeeklyAnalysis(
            report_markdown="# Bericht",
            updated_plan_markdown="# Plan",
        )
        mock_generate = mock_client_cls.return_value.models.generate_content
        mock_generate.side_effect = [
            SimpleNamespace(parsed=None, text=""),
            SimpleNamespace(parsed=None, text="{invalid json"),
            SimpleNamespace(parsed=None, text='{"report_markdown": " ", "updated_plan_markdown": "x"}'),
            SimpleNamespace(
                parsed=None,
                text='{"report_markdown": "# Bericht", "updated_plan_markdown": "# Plan"}',
            ),
        ]

        with self.assertLogs("src.analyzer", level="WARNING"):
            result = analyze_week({"zeitraum": {}}, "# Plan", _make_settings())

        self.assertEqual(result, expected)
        self.assertEqual(mock_sleep.call_args_list, [call(10), call(20)])

    @patch("src.analyzer.time.sleep")
    @patch("src.analyzer.genai.Client")
    def test_raises_runtime_error_when_all_models_fail(
        self, mock_client_cls, mock_sleep
    ) -> None:
        mock_generate = mock_client_cls.return_value.models.generate_content
        mock_generate.side_effect = TimeoutError("request timed out")

        with self.assertLogs("src.analyzer", level="WARNING"):
            with self.assertRaises(RuntimeError):
                analyze_week({"zeitraum": {}}, "# Plan", _make_settings())

        self.assertEqual(mock_generate.call_count, 6)
        self.assertEqual(mock_sleep.call_args_list, [call(10), call(20), call(10), call(20)])
        mock_client_cls.return_value.close.assert_called_once()

    @patch("src.analyzer.time.sleep")
    @patch("src.analyzer.genai.Client")
    def test_retries_httpx2_timeout_and_closes_client(
        self, mock_client_cls, mock_sleep
    ) -> None:
        import httpx2

        expected = WeeklyAnalysis(
            report_markdown="# Bericht",
            updated_plan_markdown="# Plan",
        )
        mock_generate = mock_client_cls.return_value.models.generate_content
        mock_generate.side_effect = [
            httpx2.ReadTimeout("timed out"),
            SimpleNamespace(parsed=expected, text=None),
        ]

        with self.assertLogs("src.analyzer", level="WARNING"):
            result = analyze_week({"zeitraum": {}}, "# Plan", _make_settings())

        self.assertEqual(result, expected)
        self.assertEqual(mock_sleep.call_args_list, [call(10)])
        mock_client_cls.return_value.close.assert_called_once()


if __name__ == "__main__":
    unittest.main()
