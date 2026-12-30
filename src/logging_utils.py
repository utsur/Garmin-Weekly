import logging
import uuid


class RunContextFilter(logging.Filter):
    def __init__(self, run_id: str, run_date: str) -> None:
        super().__init__()
        self.run_id = run_id
        self.run_date = run_date

    def filter(self, record: logging.LogRecord) -> bool:
        record.run_id = self.run_id
        record.run_date = self.run_date
        return True


def configure_logging(run_date: str) -> str:
    run_id = str(uuid.uuid4())
    handler = logging.StreamHandler()
    handler.addFilter(RunContextFilter(run_id, run_date))
    handler.setFormatter(
        logging.Formatter(
            "%(asctime)s %(levelname)s run_id=%(run_id)s date=%(run_date)s "
            "%(name)s: %(message)s"
        )
    )
    logging.basicConfig(level=logging.INFO, handlers=[handler], force=True)

    for noisy_logger in (
            "httpx",
            "httpx2",
            "httpcore",
            "httpcore2",
            "urllib3",
            "curl_cffi",
            "garminconnect",
            "google_genai",
            "google.genai",
    ):
        logging.getLogger(noisy_logger).setLevel(logging.WARNING)

    return run_id