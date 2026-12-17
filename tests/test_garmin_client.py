import datetime
from pathlib import Path
import tempfile
import unittest
from typing import Any
from unittest.mock import patch

from src.config import Settings
from src.garmin_client import get_weekly_data, init_garmin_client


class FakeGarminClient:
    def __init__(self) -> None:
        self.start_date = datetime.date.today() - datetime.timedelta(days=6)

    def get_activities_by_date(self, start: str, end: str) -> list[dict[str, Any]]:
        return [
            {
                "activityName": "Easy Run",
                "activityType": {"typeKey": "running"},
                "distance": None,
                "duration": 3600,
                "averageHR": "invalid",
            }
        ]

    def get_stats(self, day: str) -> dict[str, int]:
        if day == self.start_date.isoformat():
            return {"totalSteps": 0}
        return {}

    def get_sleep_data(self, day: str) -> dict[str, Any]:
        if day == self.start_date.isoformat():
            return {
                "dailySleepDTO": {
                    "sleepTimeSeconds": 0,
                    "deepSleepSeconds": 1800,
                }
            }
        return {}

    def get_hrv_data(self, day: str) -> dict[str, Any]:
        if day == self.start_date.isoformat():
            return {"hrvSummary": {"lastNightAvg": 0, "status": "BALANCED"}}
        return {}


class GarminNormalizationTests(unittest.TestCase):
    def test_missing_values_stay_missing_and_zero_stays_zero(self) -> None:
        with self.assertLogs("src.garmin_client", level="WARNING"):
            data = get_weekly_data(FakeGarminClient())
        first_day = data["tageswerte"][0]
        self.assertIsNone(data["activities"][0]["distance_km"])
        self.assertIsNone(data["activities"][0]["averageHR"])
        self.assertEqual(first_day["aktivitaet_alltag"]["schritte"], 0)
        self.assertIs(type(first_day["aktivitaet_alltag"]["schritte"]), int)
        self.assertIsNone(first_day["aktivitaet_alltag"]["aktive_kcal"])
        self.assertEqual(first_day["schlaf"]["dauer_stunden"], 0)
        self.assertEqual(first_day["schlaf"]["tiefschlaf_min"], 30)
        self.assertIs(type(first_day["schlaf"]["tiefschlaf_min"]), int)
        self.assertEqual(first_day["hrv"]["nacht_schnitt"], 0)
        self.assertEqual(first_day["datenverfuegbarkeit"]["alltag"], "available")
        self.assertEqual(data["tageswerte"][1]["datenverfuegbarkeit"]["alltag"], "empty")

    def test_failed_daily_fetch_is_marked_as_error(self) -> None:
        client = FakeGarminClient()
        client.get_stats = lambda day: (_ for _ in ()).throw(TimeoutError())
        with self.assertLogs("src.garmin_client", level="WARNING"):
            data = get_weekly_data(client)
        self.assertEqual(data["tageswerte"][0]["datenverfuegbarkeit"]["alltag"], "error")
        self.assertIsNone(data["tageswerte"][0]["aktivitaet_alltag"]["schritte"])

    def test_init_garmin_client_requires_credentials_without_saved_tokens(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            settings = Settings(
                garmin_email=None,
                garmin_password=None,
                garmin_token_dir=Path(tmp_dir),
                gemini_api_key="test-key",
                gemini_model="primary-model",
                gemini_fallback_model=None,
                smtp_host="smtp.example.com",
                smtp_port=587,
                smtp_user="reports@example.com",
                smtp_password="smtp-password",
                email_to="you@example.com",
            )
            with self.assertRaisesRegex(ValueError, "GARMIN_EMAIL"):
                init_garmin_client(settings)

    def test_ignores_hidden_files_in_token_dir(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            (Path(tmp_dir) / ".DS_Store").write_bytes(b"junk")
            settings = Settings(
                garmin_email=None,
                garmin_password=None,
                garmin_token_dir=Path(tmp_dir),
                gemini_api_key="test-key",
                gemini_model="primary-model",
                gemini_fallback_model=None,
                smtp_host="smtp.example.com",
                smtp_port=587,
                smtp_user="reports@example.com",
                smtp_password="smtp-password",
                email_to="you@example.com",
            )
            with self.assertRaisesRegex(ValueError, "GARMIN_EMAIL"):
                init_garmin_client(settings)

    def test_non_interactive_mfa_raises_clear_runtime_error(self) -> None:
        class NonTtyStdin:
            def isatty(self) -> bool:
                return False

        def fake_garmin_ctor(*, email, password, prompt_mfa):
            prompt_mfa()

        with tempfile.TemporaryDirectory() as tmp_dir:
            settings = Settings(
                garmin_email="athlete@example.com",
                garmin_password="secret",
                garmin_token_dir=Path(tmp_dir),
                gemini_api_key="test-key",
                gemini_model="primary-model",
                gemini_fallback_model=None,
                smtp_host="smtp.example.com",
                smtp_port=587,
                smtp_user="reports@example.com",
                smtp_password="smtp-password",
                email_to="you@example.com",
            )
            with patch("src.garmin_client.sys.stdin", NonTtyStdin()), patch(
                "src.garmin_client.garminconnect.Garmin", side_effect=fake_garmin_ctor
            ):
                with self.assertRaisesRegex(RuntimeError, "TTY"):
                    init_garmin_client(settings)



if __name__ == "__main__":
    unittest.main()
