import datetime
import os
import shutil
import smtplib
import ssl
from email.message import EmailMessage
from pathlib import Path

from dotenv import load_dotenv

try:
    from analyzer import analyze_week
    from garmin_client import get_weekly_data, init_garmin_client
except ImportError:
    from src.analyzer import analyze_week
    from src.garmin_client import get_weekly_data, init_garmin_client

load_dotenv()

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
) -> None:
    smtp_host = os.getenv("SMTP_HOST")
    smtp_port = int(os.getenv("SMTP_PORT", "587"))
    smtp_user = os.getenv("SMTP_USER")
    smtp_password = os.getenv("SMTP_PASSWORD")
    email_to = os.getenv("EMAIL_TO") or smtp_user

    missing = [
        name
        for name, val in [
            ("SMTP_HOST", smtp_host),
            ("SMTP_USER", smtp_user),
            ("SMTP_PASSWORD", smtp_password),
            ("EMAIL_TO", email_to),
        ]
        if not val
    ]
    if missing:
        raise ValueError(f"Fehlende SMTP-Variablen in .env: {', '.join(missing)}")

    msg = EmailMessage()
    msg["Subject"] = f"Garmin Wochenbericht ({end_date})"
    msg["From"] = smtp_user
    msg["To"] = email_to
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
    if smtp_port == 465:
        with smtplib.SMTP_SSL(
            smtp_host, smtp_port, context=context, timeout=30
        ) as server:
            server.login(smtp_user, smtp_password)
            server.send_message(msg)
    else:
        with smtplib.SMTP(smtp_host, smtp_port, timeout=30) as server:
            server.ehlo()
            server.starttls(context=context)
            server.ehlo()
            server.login(smtp_user, smtp_password)
            server.send_message(msg)


def run_pipeline() -> None:
    ensure_training_plan()
    current_plan = PLAN_PATH.read_text(encoding="utf-8")

    client = init_garmin_client()
    garmin_data = get_weekly_data(client)
    analysis = analyze_week(garmin_data, current_plan)

    report_path, end_date = save_outputs(
        garmin_data=garmin_data,
        report_md=analysis.report_markdown,
        updated_plan_md=analysis.updated_plan_markdown,
    )
    print(f"Report gespeichert unter: {report_path}")
    print(f"Trainingsplan aktualisiert: {PLAN_PATH}")

    send_report_email(
        end_date=end_date,
        report_md=analysis.report_markdown,
        updated_plan_md=analysis.updated_plan_markdown,
        report_filename=report_path.name,
    )
    print("Wochenbericht per E-Mail versendet.")


if __name__ == "__main__":
    run_pipeline()
