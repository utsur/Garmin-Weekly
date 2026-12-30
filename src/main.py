import datetime
import logging
import os
import smtplib
import ssl
import sys
import tempfile
import time
from email.message import EmailMessage
from pathlib import Path

from pydantic import ValidationError

from src.analyzer import analyze_week
from src.config import Settings, load_settings
from src.garmin_client import get_weekly_data, init_garmin_client
from src.logging_utils import configure_logging

logger = logging.getLogger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = PROJECT_ROOT / "data"
PLAN_PATH = DATA_DIR / "trainingsplan.md"
PLAN_BACKUP_PATH = DATA_DIR / "trainingsplan.md.bak"
EXAMPLE_PLAN_PATH = DATA_DIR / "trainingsplan.example.md"
REPORTS_DIR = DATA_DIR / "reports"
_SECRET_ENV_VARS = ("GARMIN_PASSWORD", "GEMINI_API_KEY", "SMTP_PASSWORD")


def ensure_writable_dir(directory: Path) -> None:
    if directory.is_symlink():
        raise ValueError(f"Directory must not be a symlink: {directory}")
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    if os.name != "nt":
        directory.chmod(0o700)
    try:
        with tempfile.TemporaryFile(dir=directory):
            pass
    except OSError as exc:
        raise PermissionError(f"Directory is not writable: {directory}") from exc


def _atomic_write_text(path: Path, content: str) -> None:
    if path.is_symlink():
        raise ValueError(f"Target file must not be a symlink: {path}")
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as tmp_file:
            tmp_file.write(content)
            tmp_file.flush()
            if os.name != "nt":
                os.chmod(tmp_file.fileno(), 0o600)
            os.fsync(tmp_file.fileno())
            tmp_path = Path(tmp_file.name)
        os.replace(tmp_path, path)
    except Exception:
        if tmp_path is not None:
            tmp_path.unlink(missing_ok=True)
        raise


def ensure_training_plan() -> None:
    ensure_writable_dir(DATA_DIR)
    ensure_writable_dir(REPORTS_DIR)
    if PLAN_PATH.exists():
        if PLAN_PATH.is_symlink():
            raise ValueError(f"Training plan must not be a symlink: {PLAN_PATH}")
        if os.name != "nt":
            PLAN_PATH.chmod(0o600)
        if not PLAN_PATH.read_text(encoding="utf-8").strip():
            raise ValueError(f"Training plan is empty: {PLAN_PATH}")
        return
    if EXAMPLE_PLAN_PATH.exists():
        _atomic_write_text(PLAN_PATH, EXAMPLE_PLAN_PATH.read_text(encoding="utf-8"))
        logger.warning(
            "Initialized %s from example template; customize it for your training goals.",
            PLAN_PATH,
        )
        return
    raise FileNotFoundError(
        f"Weder {PLAN_PATH} noch die Vorlage {EXAMPLE_PLAN_PATH} gefunden."
    )


def _resolve_end_date(garmin_data: dict, fallback_date: str | None = None) -> str:
    zeitraum = garmin_data.get("zeitraum") or {}
    raw_end_date = (
        zeitraum.get("end")
        or zeitraum.get("ende")
        or fallback_date
        or datetime.date.today().isoformat()
    )
    return datetime.date.fromisoformat(str(raw_end_date)).isoformat()


def save_outputs(
    garmin_data: dict,
    report_md: str,
    updated_plan_md: str,
    fallback_date: str | None = None,
) -> tuple[Path, str]:
    ensure_writable_dir(REPORTS_DIR)
    end_date = _resolve_end_date(garmin_data, fallback_date)

    report_path = REPORTS_DIR / f"{end_date}_report.md"
    already_saved_for_period = report_path.exists() and PLAN_BACKUP_PATH.exists()

    _atomic_write_text(report_path, report_md)
    if PLAN_PATH.exists() and not already_saved_for_period:
        _atomic_write_text(PLAN_BACKUP_PATH, PLAN_PATH.read_text(encoding="utf-8"))
    _atomic_write_text(PLAN_PATH, updated_plan_md)

    return report_path, end_date


def _deliver_email(msg: EmailMessage, settings: Settings) -> None:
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
        report_md,
        subtype="markdown",
        charset="utf-8",
        filename=report_filename,
    )
    msg.add_attachment(
        updated_plan_md,
        subtype="markdown",
        charset="utf-8",
        filename="trainingsplan.md",
    )

    max_attempts = 3
    for attempt in range(1, max_attempts + 1):
        try:
            _deliver_email(msg, settings)
            return
        except (
            smtplib.SMTPAuthenticationError,
            smtplib.SMTPRecipientsRefused,
            smtplib.SMTPSenderRefused,
        ):
            raise
        except (smtplib.SMTPException, OSError) as exc:
            if attempt >= max_attempts:
                raise
            wait_seconds = 5 * attempt
            logger.warning(
                "SMTP delivery failed (%s, attempt %d/%d); retrying in %d seconds.",
                type(exc).__name__,
                attempt,
                max_attempts,
                wait_seconds,
            )
            time.sleep(wait_seconds)


def _redact_secrets(message: str) -> str:
    sanitized = message
    for env_name in _SECRET_ENV_VARS:
        secret = (os.getenv(env_name) or "").strip()
        if secret:
            sanitized = sanitized.replace(secret, "[REDACTED]")
    return sanitized


def _format_safe_error(exc: BaseException) -> str:
    if isinstance(exc, ValidationError):
        details = "; ".join(
            f"{'.'.join(str(part) for part in err.get('loc', ()))}: {err.get('msg', 'invalid')}"
            for err in exc.errors(include_input=False)
        )
        return _redact_secrets(details or "Schema validation failed.")
    message = _redact_secrets(str(exc).splitlines()[0] if str(exc) else type(exc).__name__)
    if exc.__cause__ is not None:
        return f"{message} (cause: {type(exc.__cause__).__name__}: {_format_safe_error(exc.__cause__)})"
    return message


def run_pipeline(
    settings: Settings, run_date: datetime.date | None = None
) -> None:
    effective_date = run_date or datetime.date.today()
    ensure_training_plan()

    logger.info("Starting Garmin data collection.")
    client = init_garmin_client(settings)
    garmin_data = get_weekly_data(client, end_date=effective_date)
    logger.info(
        "Collected data for %s through %s.",
        garmin_data["zeitraum"]["start"],
        garmin_data["zeitraum"]["end"],
    )

    period_end = _resolve_end_date(garmin_data, effective_date.isoformat())
    current_plan = PLAN_PATH.read_text(encoding="utf-8")
    if (REPORTS_DIR / f"{period_end}_report.md").exists() and PLAN_BACKUP_PATH.exists():
        backup_plan = PLAN_BACKUP_PATH.read_text(encoding="utf-8")
        if backup_plan.strip():
            logger.info(
                "Existing report for %s detected; using baseline backup plan to prevent double progression.",
                period_end,
            )
            current_plan = backup_plan

    analysis = analyze_week(garmin_data, current_plan, settings)

    report_path, end_date = save_outputs(
        garmin_data=garmin_data,
        report_md=analysis.report_markdown,
        updated_plan_md=analysis.updated_plan_markdown,
        fallback_date=effective_date.isoformat(),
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
    logger.info("Weekly report email sent.")


def main() -> int:
    run_date = datetime.date.today()
    configure_logging(run_date.isoformat())
    logger.info("Pipeline started.")
    try:
        settings = load_settings()
        run_pipeline(settings, run_date=run_date)
    except Exception as exc:
        logger.error("Pipeline failed (%s): %s", type(exc).__name__, _format_safe_error(exc))
        return 1
    logger.info("Pipeline completed successfully.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
