import os
import pathlib
import garminconnect
import datetime
from dotenv import load_dotenv

load_dotenv()

email = os.getenv("GARMIN_EMAIL")
password = os.getenv("GARMIN_PASSWORD")
path = pathlib.Path(os.getenv("GARMIN_TOKEN_DIR", "data/tokens"))

def init_garmin_client() -> garminconnect.Garmin:
    if path.exists() and any(path.iterdir()):
        try:
            client = garminconnect.Garmin()
            client.login(str(path))
            return client
        except Exception as e:
            print(f"Token-Login failed ({e}), try new login...")

    if not email or not password:
        raise ValueError("GARMIN_EMAIL und GARMIN_PASSWORD have to be defined in .env...")

    path.mkdir(parents=True, exist_ok=True)
    client = garminconnect.Garmin(
        email=email,
        password=password,
        prompt_mfa=lambda: input("MFA-Code: ").strip(),
    )
    client.login(str(path))
    return client

def _safe_fetch(fetch_fn, day_str: str) -> dict:
    try:
        return fetch_fn(day_str) or {}
    except Exception as e:
        print(f"Warnung: Abruf fehlgeschlagen fuer {day_str} ({e})")
        return {}

def get_weekly_data(client: garminconnect.Garmin) -> dict:
    end_date = datetime.date.today()
    start_date = end_date - datetime.timedelta(days=6)
    activities = client.get_activities_by_date(start_date.isoformat(), end_date.isoformat())

    all_activities = []
    for activity in activities:
        entry = {
            "activityName": activity.get("activityName"),
            "activityType": (activity.get("activityType") or {}).get("typeKey"),
            "startTimeLocal": activity.get("startTimeLocal"),
            "distance_km": round((activity.get("distance") or 0) / 1000, 2),
            "duration_min": round((activity.get("duration") or 0) / 60, 1),
            "averageHR": activity.get("averageHR"),
            "maxHR": activity.get("maxHR"),
            "calories": activity.get("calories"),
        }
        all_activities.append(entry)

        daily_metrics = []
        for i in range(7):
            day_str = (start_date + datetime.timedelta(days=i)).isoformat()

            stats = _safe_fetch(client.get_stats, day_str)
            sleep_raw = _safe_fetch(client.get_sleep_data, day_str)
            hrv_raw = _safe_fetch(client.get_hrv_data, day_str)

            sleep_dto = sleep_raw.get("dailySleepDTO") or {}
            sleep_overall = (sleep_dto.get("sleepScores") or {}).get("overall") or {}
            sleep_need = sleep_dto.get("sleepNeed") or {}

            hrv_summary = hrv_raw.get("hrvSummary") or {}
            hrv_baseline = hrv_summary.get("baseline") or {}

            day_entry = {
                "datum": day_str,
                "aktivitaet_alltag": {
                    "schritte": stats.get("totalSteps"),
                    "schrittziel": stats.get("dailyStepGoal"),
                    "aktive_kcal": stats.get("activeKilocalories"),
                    "moderate_minuten": stats.get("moderateIntensityMinutes"),
                    "intensive_minuten": stats.get("vigorousIntensityMinutes"),
                },
                "herz_und_stress": {
                    "ruhepuls": stats.get("restingHeartRate"),
                    "ruhepuls_7_tage_schnitt": stats.get("lastSevenDaysAvgRestingHeartRate"),
                    "stress_schnitt": stats.get("averageStressLevel"),
                    "stress_max": stats.get("maxStressLevel"),
                    "stress_ruhe_prozent": stats.get("restStressPercentage"),
                    "stress_hoch_prozent": stats.get("highStressPercentage"),
                },
                "body_battery": {
                    "beim_aufwachen": stats.get("bodyBatteryAtWakeTime"),
                    "max": stats.get("bodyBatteryHighestValue"),
                    "min": stats.get("bodyBatteryLowestValue"),
                    "geladen": stats.get("bodyBatteryChargedValue"),
                    "verbraucht": stats.get("bodyBatteryDrainedValue"),
                },
                "schlaf": {
                    "dauer_stunden": round((sleep_dto.get("sleepTimeSeconds") or 0) / 3600, 2),
                    "tiefschlaf_min": round((sleep_dto.get("deepSleepSeconds") or 0) / 60),
                    "leichtschlaf_min": round((sleep_dto.get("lightSleepSeconds") or 0) / 60),
                    "rem_min": round((sleep_dto.get("remSleepSeconds") or 0) / 60),
                    "wach_min": round((sleep_dto.get("awakeSleepSeconds") or 0) / 60),
                    "schlaf_stress_schnitt": sleep_dto.get("avgSleepStress"),
                    "schlaf_hf_schnitt": sleep_dto.get("avgHeartRate"),
                    "score": sleep_overall.get("value"),
                    "bewertung": sleep_overall.get("qualifierKey"),
                    "bedarf_stunden": round((sleep_need.get("actual") or 0) / 60, 2),
                },
                "hrv": {
                    "nacht_schnitt": hrv_summary.get("lastNightAvg"),
                    "wochen_schnitt": hrv_summary.get("weeklyAvg"),
                    "status": hrv_summary.get("status"),
                    "baseline_min": hrv_baseline.get("balancedLow"),
                    "baseline_max": hrv_baseline.get("balancedUpper"),
                },
            }
            daily_metrics.append(day_entry)

        return {
            "zeitraum": {
                "start": start_date.isoformat(),
                "end": end_date.isoformat(),
            },
            "activities": all_activities,
            "tageswerte": daily_metrics,
        }


if __name__ == "__main__":
    garmin = init_garmin_client()
    print(f"Eingeloggt als: {garmin.get_full_name()}")

