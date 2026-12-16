import datetime
import logging
import shutil
import smtplib
import ssl
import sys
from email.message import EmailMessage
from pathlib import Path

try:
    from config import Settings, load_settings
    from logging_utils import configure_logging
    from analyzer import analyze_week
    from garmin_client import get_weekly_data, init_garmin_client
except ImportError:
    from src.config import Settings, load_settings
    from src.logging_utils import configure_logging
    from src.analyzer import analyze_week
    from src.garmin_client import get_weekly_data, init_garmin_client

logger = logging.getLogger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = PROJECT_ROOT / "data"
PLAN_PATH = DATA_DIR / "trainingsplan.md"
EXAMPLE_PLAN_PATH = DATA_DIR / "trainingsplan.example.md"
REPORTS_DIR = DATA_DIR / "reports"


def ensure_training_plan() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    if PLAN_PATH.exists():
        if not PLAN_PATH.read_text(encoding="utf-8").strip():
            raise ValueError(f"Training plan is empty: {PLAN_PATH}")
        return
    if EXAMPLE_PLAN_PATH.exists():
        shutil.copyfile(EXAMPLE_PLAN_PATH, PLAN_PATH)
        return
    raise FileNotFoundError(
        f"Weder {PLAN_PATH} noch die Vorlage {EXAMPLE_PLAN_PATH} gefunden."
    )


def save_outputs(
    garmin_data: dict, report_md: str, updated_plan_md: str
) -> tuple[Path, str]:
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

    return report_path, end_date


def send_report_email(
    end_date: str,
    report_md: str,
    updated_plan_md: str,
    report_filename: str,
    settings: Settings,
) -> None:
    msg = EmailMessage()
    msg["Subject"] = f"Garmin Wochenbericht ({end_date})"
    msg["From"] = settings.smtp_user
    msg["To"] = settings.email_to
    msg.set_content(report_md)

    msg.add_attachment(
        report_md.encode("utf-8"),
        maintype="text",
        subtype="markdown",
        filename=report_filename,
    )
    msg.add_attachment(
        updated_plan_md.encode("utf-8"),
        maintype="text",
        subtype="markdown",
        filename="trainingsplan.md",
    )

    context = ssl.create_default_context()
    if settings.smtp_port == 465:
        with smtplib.SMTP_SSL(
            settings.smtp_host, settings.smtp_port, context=context, timeout=30
        ) as server:
            server.login(settings.smtp_user, settings.smtp_password)
            server.send_message(msg)
    else:
        with smtplib.SMTP(
            settings.smtp_host, settings.smtp_port, timeout=30
        ) as server:
            server.ehlo()
            server.starttls(context=context)
            server.ehlo()
            server.login(settings.smtp_user, settings.smtp_password)
            server.send_message(msg)


def run_pipeline(settings: Settings) -> None:
    ensure_training_plan()
    current_plan = PLAN_PATH.read_text(encoding="utf-8")

    logger.info("Starting Garmin data collection.")
    client = init_garmin_client(settings)
    garmin_data = get_weekly_data(client)
    logger.info(
        "Collected data for %s through %s.",
        garmin_data["zeitraum"]["start"],
        garmin_data["zeitraum"]["end"],
    )
    analysis = analyze_week(garmin_data, current_plan, settings)

    report_path, end_date = save_outputs(
        garmin_data=garmin_data,
        report_md=analysis.report_markdown,
        updated_plan_md=analysis.updated_plan_markdown,
    )
    logger.info("Report saved to %s.", report_path)
    logger.info("Training plan updated at %s.", PLAN_PATH)

    send_report_email(
        end_date=end_date,
        report_md=analysis.report_markdown,
        updated_plan_md=analysis.updated_plan_markdown,
        report_filename=report_path.name,
        settings=settings,
    )
    logger.info("Weekly report sent to %s.", settings.email_to)


def main() -> int:
    run_date = datetime.date.today().isoformat()
    configure_logging(run_date)
    logger.info("Pipeline started.")
    try:
        settings = load_settings()
        run_pipeline(settings)
    except Exception:
        logger.exception("Pipeline failed.")
        return 1
    logger.info("Pipeline completed successfully.")
    return 0


if __name__ == "__main__":
    sys.exit(main())