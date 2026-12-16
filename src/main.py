import datetime
import shutil
from pathlib import Path
from analyzer import analyze_week
from garmin_client import get_weekly_data, init_garmin_client

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = PROJECT_ROOT / "data"
PLAN_PATH = DATA_DIR / "trainingsplan.md"
EXAMPLE_PLAN_PATH = DATA_DIR / "trainingsplan.example.md"
REPORTS_DIR = DATA_DIR / "reports"


def ensure_training_plan() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    if PLAN_PATH.exists():
        return
    if EXAMPLE_PLAN_PATH.exists():
        shutil.copyfile(EXAMPLE_PLAN_PATH, PLAN_PATH)
        return
    raise FileNotFoundError(
        f"Weder {PLAN_PATH} noch die Vorlage {EXAMPLE_PLAN_PATH} gefunden."
    )


def save_outputs(garmin_data: dict, report_md: str, updated_plan_md: str) -> Path:
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)

    zeitraum = garmin_data.get("zeitraum") or {}
    end_date = (
        zeitraum.get("end")
        or zeitraum.get("ende")
        or datetime.date.today().isoformat()
    )

    report_path = REPORTS_DIR / f"{end_date}_report.md"
    report_path.write_text(report_md, encoding="utf-8")
    PLAN_PATH.write_text(updated_plan_md, encoding="utf-8")

    return report_path


def run_pipeline() -> None:
    ensure_training_plan()
    current_plan = PLAN_PATH.read_text(encoding="utf-8")

    client = init_garmin_client()
    garmin_data = get_weekly_data(client)
    analysis = analyze_week(garmin_data, current_plan)

    report_path = save_outputs(
        garmin_data=garmin_data,
        report_md=analysis.report_markdown,
        updated_plan_md=analysis.updated_plan_markdown,
    )
    print(f"Report gespeichert unter: {report_path}")
    print(f"Trainingsplan aktualisiert: {PLAN_PATH}")


if __name__ == "__main__":
    run_pipeline()
