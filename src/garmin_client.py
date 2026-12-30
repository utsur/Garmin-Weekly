import datetime
import logging
import math
import os
import sys
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any
import garminconnect
from src.config import Settings

logger = logging.getLogger(__name__)
_WEEKDAYS_DE = (
    "Montag",
    "Dienstag",
    "Mittwoch",
    "Donnerstag",
    "Freitag",
    "Samstag",
    "Sonntag",
)


def _harden_token_permissions(token_dir: Path) -> None:
    if token_dir.is_symlink():
        raise ValueError(f"Token directory must not be a symlink: {token_dir}")
    if os.name == "nt" or not token_dir.is_dir():
        return
    token_dir.chmod(0o700)
    for entry in token_dir.iterdir():
        if entry.is_symlink():
            raise ValueError(f"Token file must not be a symlink: {entry}")
        if entry.is_file():
            entry.chmod(0o600)


def _has_saved_tokens(token_dir: Path) -> bool:
    return token_dir.is_dir() and any(
        entry.is_file() and not entry.name.startswith(".")
        for entry in token_dir.iterdir()
    )

def _prompt_mfa() -> str:
    if sys.stdin is None or not sys.stdin.isatty():
        raise RuntimeError(
            "Garmin MFA required, but no interactive TTY is available. "
            "Refresh the saved Garmin token session interactively."
        )
    return input("MFA code: ").strip()


def init_garmin_client(settings: Settings) -> garminconnect.Garmin:
    token_dir = settings.garmin_token_dir
    if token_dir.is_symlink():
        raise ValueError(f"Token directory must not be a symlink: {token_dir}")
    if _has_saved_tokens(token_dir):
        _harden_token_permissions(token_dir)
        try:
            client = garminconnect.Garmin()
            client.login(str(token_dir))
            _harden_token_permissions(token_dir)
            logger.info("Authenticated to Garmin using the saved session.")
            return client
        except (
            garminconnect.GarminConnectTooManyRequestsError,
            garminconnect.GarminConnectConnectionError,
        ):
            raise
        except Exception as exc:
            logger.warning(
                "Saved Garmin session failed (%s); attempting fresh login.",
                type(exc).__name__,
            )

    if not settings.garmin_email or not settings.garmin_password:
        raise ValueError(
            "GARMIN_EMAIL and GARMIN_PASSWORD are required when no valid Garmin token session exists."
        )

    token_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    _harden_token_permissions(token_dir)

    client = garminconnect.Garmin(
        email=settings.garmin_email,
        password=settings.garmin_password,
        prompt_mfa=_prompt_mfa,
    )
    client.login(str(token_dir))
    _harden_token_permissions(token_dir)
    logger.info("Authenticated to Garmin with a fresh login.")
    return client


def _safe_fetch(
    fetch_fn: Callable[[str], Any], day_str: str, source: str
) -> tuple[dict[str, Any], str]:
    try:
        result = fetch_fn(day_str)
    except Exception as exc:
        logger.warning(
            "Garmin %s data unavailable for %s (%s).",
            source,
            day_str,
            type(exc).__name__,
        )
        return {}, "error"

    if result is None:
        logger.warning("Garmin %s returned no data for %s.", source, day_str)
        return {}, "empty"
    if not isinstance(result, Mapping):
        logger.warning("Garmin %s returned an invalid response for %s.", source, day_str)
        return {}, "invalid"
    if not result:
        logger.warning("Garmin %s returned an empty response for %s.", source, day_str)
        return {}, "empty"
    return dict(result), "available"


def _number(
    value: Any, divisor: float = 1, digits: int | None = None
) -> int | float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if not math.isfinite(value) or value < 0:
        return None
    normalized = value if divisor == 1 else value / divisor
    if digits is None:
        return normalized
    return round(normalized) if digits == 0 else round(normalized, digits)


def _text(value: Any, max_length: int = 80) -> str | None:
    if not isinstance(value, str):
        return None
    cleaned = "".join(ch for ch in value if ch.isprintable()).strip()
    if not cleaned:
        return None
    return cleaned[:max_length]


def _start_time_minute(value: Any) -> str | None:
    cleaned = _text(value, max_length=32)
    if cleaned is None:
        return None
    return cleaned[:16]

def _nested_mapping(parent: Mapping[str, Any], key: str) -> dict[str, Any]:
    value = parent.get(key)
    return dict(value) if isinstance(value, Mapping) else {}


def get_weekly_data(
    client: garminconnect.Garmin,
    end_date: datetime.date | None = None,
) -> dict[str, Any]:
    resolved_end_date = end_date or datetime.date.today()
    start_date = resolved_end_date - datetime.timedelta(days=6)
    activities_raw = client.get_activities_by_date(
        start_date.isoformat(), resolved_end_date.isoformat()
    )
    if activities_raw is None:
        activities_raw = []
    if not isinstance(activities_raw, list):
        raise ValueError("Garmin activities response must be a list.")

    all_activities = []
    for index, activity in enumerate(activities_raw):
        if not isinstance(activity, Mapping):
            raise ValueError(f"Garmin activity at index {index} is not an object.")
        activity_type = _nested_mapping(activity, "activityType")
        all_activities.append(
            {
                "activityType": _text(activity_type.get("typeKey")),
                "startTimeLocal": _start_time_minute(activity.get("startTimeLocal")),
                "distance_km": _number(activity.get("distance"), 1000, 2),
                "duration_min": _number(activity.get("duration"), 60, 1),
                "averageHR": _number(activity.get("averageHR")),
                "maxHR": _number(activity.get("maxHR")),
                "calories": _number(activity.get("calories")),
            }
        )

    today = datetime.date.today()
    daily_metrics = []
    for i in range(7):
        day_date = start_date + datetime.timedelta(days=i)
        day_str = day_date.isoformat()
        stats, stats_status = _safe_fetch(client.get_stats, day_str, "daily stats")
        sleep_raw, sleep_status = _safe_fetch(
            client.get_sleep_data, day_str, "sleep"
        )
        hrv_raw, hrv_status = _safe_fetch(client.get_hrv_data, day_str, "HRV")

        sleep_dto = _nested_mapping(sleep_raw, "dailySleepDTO")
        if sleep_status == "available" and not sleep_dto:
            sleep_status = "invalid"
            logger.warning(
                "Garmin sleep response has no daily sleep data for %s.", day_str
            )
        sleep_scores = _nested_mapping(sleep_dto, "sleepScores")
        sleep_overall = _nested_mapping(sleep_scores, "overall")
        sleep_need = _nested_mapping(sleep_dto, "sleepNeed")

        hrv_summary = _nested_mapping(hrv_raw, "hrvSummary")
        if hrv_status == "available" and not hrv_summary:
            hrv_status = "invalid"
            logger.warning("Garmin HRV response has no summary for %s.", day_str)
        hrv_baseline = _nested_mapping(hrv_summary, "baseline")

        daily_metrics.append(
            {
                "datum": day_str,
                "wochentag": _WEEKDAYS_DE[day_date.weekday()],
                "unvollstaendiger_tag": day_date >= today,
                "datenverfuegbarkeit": {
                    "alltag": stats_status,
                    "schlaf": sleep_status,
                    "hrv": hrv_status,
                },
                "aktivitaet_alltag": {
                    "schritte": _number(stats.get("totalSteps")),
                    "schrittziel": _number(stats.get("dailyStepGoal")),
                    "aktive_kcal": _number(stats.get("activeKilocalories")),
                    "moderate_minuten": _number(stats.get("moderateIntensityMinutes")),
                    "intensive_minuten": _number(stats.get("vigorousIntensityMinutes")),
                },
                "herz_und_stress": {
                    "ruhepuls": _number(stats.get("restingHeartRate")),
                    "ruhepuls_7_tage_schnitt": _number(
                        stats.get("lastSevenDaysAvgRestingHeartRate")
                    ),
                    "stress_schnitt": _number(stats.get("averageStressLevel")),
                    "stress_max": _number(stats.get("maxStressLevel")),
                    "stress_ruhe_prozent": _number(stats.get("restStressPercentage")),
                    "stress_hoch_prozent": _number(stats.get("highStressPercentage")),
                },
                "body_battery": {
                    "beim_aufwachen": _number(stats.get("bodyBatteryAtWakeTime")),
                    "max": _number(stats.get("bodyBatteryHighestValue")),
                    "min": _number(stats.get("bodyBatteryLowestValue")),
                    "geladen": _number(stats.get("bodyBatteryChargedValue")),
                    "verbraucht": _number(stats.get("bodyBatteryDrainedValue")),
                },
                "schlaf": {
                    "dauer_stunden": _number(
                        sleep_dto.get("sleepTimeSeconds"), 3600, 2
                    ),
                    "tiefschlaf_min": _number(
                        sleep_dto.get("deepSleepSeconds"), 60, 0
                    ),
                    "leichtschlaf_min": _number(
                        sleep_dto.get("lightSleepSeconds"), 60, 0
                    ),
                    "rem_min": _number(sleep_dto.get("remSleepSeconds"), 60, 0),
                    "wach_min": _number(sleep_dto.get("awakeSleepSeconds"), 60, 0),
                    "schlaf_stress_schnitt": _number(sleep_dto.get("avgSleepStress")),
                    "schlaf_hf_schnitt": _number(sleep_dto.get("avgHeartRate")),
                    "score": _number(sleep_overall.get("value")),
                    "bewertung": _text(sleep_overall.get("qualifierKey")),
                    "bedarf_stunden": _number(sleep_need.get("actual"), 60, 2),
                },
                "hrv": {
                    "nacht_schnitt": _number(hrv_summary.get("lastNightAvg")),
                    "wochen_schnitt": _number(hrv_summary.get("weeklyAvg")),
                    "status": _text(hrv_summary.get("status")),
                    "baseline_min": _number(hrv_baseline.get("balancedLow")),
                    "baseline_max": _number(hrv_baseline.get("balancedUpper")),
                },
            }
        )

    if all(
        status == "error"
        for day in daily_metrics
        for status in day["datenverfuegbarkeit"].values()
    ):
        raise RuntimeError(
            "Garmin daily health data failed across all 7 days; aborting to preserve existing plan."
        )

    return {
        "zeitraum": {
            "start": start_date.isoformat(),
            "end": resolved_end_date.isoformat(),
        },
        "activities_status": "available" if all_activities else "empty",
        "activities": all_activities,
        "tageswerte": daily_metrics,
    }


if __name__ == "__main__":
    from src.config import load_settings
    from src.logging_utils import configure_logging

    configure_logging(datetime.date.today().isoformat())
    settings = load_settings()
    init_garmin_client(settings)
    logger.info("Garmin authentication check succeeded.")
