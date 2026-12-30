# Garmin Weekly
Garmin Weekly collects the last seven days of Garmin Connect activity, sleep,
HRV, stress, and Body Battery data. It asks the Google Gemini API to compare
those data with the current training plan, saves a German Markdown report and
next week's plan, then emails both documents.

> [!NOTE]
> **Status (Work in Progress) & Language Support:** This repository is an active
> work-in-progress project. Prompts, data labels, generated reports, and
> training plans currently support **German only**. Future iterations aim to add
> configurable language support, multi-week training history, and local/self-hosted
> LLM options (such as Ollama) so health data does not need to leave your own
> environment.

## Requirements and setup
- Python 3.12 (also used by the Docker image)
- A Garmin Connect account
- A Google AI API key and a Gemini model enabled for that key
- SMTP credentials for sending the report
Copy `.env.example` to `.env` and set the credentials. `GEMINI_MODEL` must be
the exact model ID shown as available to your project in Google AI Studio. The
model must support `generateContent` and JSON-schema responses. The optional
`GEMINI_FALLBACK_MODEL` is tried after transient API failures. No model ID is
hard-coded: available Gemini IDs change by project and over time.
The Python dependencies are pinned in `requirements.txt` to the versions used
by this repository:
| Package | Pinned version |
| --- | --- |
| `garminconnect` | `0.3.22` |
| `google-genai` | `3.11.0` |
| `pydantic` | `2.14.4` |
| `python-dotenv` | `1.2.4` |
Install and run locally:
```sh
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
python -m src.main
```
The first run copies `data/trainingsplan.example.md` to
`data/trainingsplan.md`. Edit that file before relying on generated plans.
Each run writes `data/reports/<end-date>_report.md` and updates the plan.

## Docker
```sh
cp .env.example .env
# Edit .env and data/trainingsplan.md
docker compose build
docker compose run --rm garmin-weekly
```
The Compose service mounts `./data` into the container so the plan, reports,
and Garmin login tokens persist across runs. For recurring runs, schedule a
one-off Compose run with the host's cron (replace the checkout path and adjust
the time as needed):
```cron
0 18 * * 0 cd /opt/garmin-weekly && /usr/bin/docker compose run --rm -T garmin-weekly >> data/cron.log 2>&1
```
Build the image before enabling the cron job, and ensure the cron environment
can access Docker. Garmin MFA is interactive; unattended runs need a valid
saved Garmin token session in `data/tokens/`.

## Configuration and runtime behavior
`src/main.py` validates all required settings before starting the pipeline.The required settings are `GEMINI_API_KEY`, `GEMINI_MODEL`, `SMTP_HOST`,
`SMTP_USER`, and `SMTP_PASSWORD`. `GARMIN_EMAIL` and `GARMIN_PASSWORD` are only
required when no valid saved Garmin token session exists in `GARMIN_TOKEN_DIR`.
Logs include a per-run UUID and run date. A failed stage is logged with its
exception and the process exits with status 1. Garmin daily stats, sleep, and
HRV availability are recorded per day; missing metric values remain `null`
instead of being reported as zero. Check the `datenverfuegbarkeit` fields in
the data sent to Gemini when reviewing reports.

## Privacy and security
This application processes personal health and activity data. Garmin metrics
and the training plan are sent to Google Gemini for analysis; the generated
report and plan are sent to the configured email address. Free-tier Google AI
Studio API keys may allow Google to retain prompts for model improvement and
review, whereas paid-tier billing projects restrict model-training use—review
the applicable Google Gemini and email provider privacy terms before running.
Garmin activity titles are omitted and start times are truncated to minute
precision before calling Gemini to avoid leaking GPS city/neighborhood names.
The `data/` directory can contain sensitive training plans, reports, and Garmin
authentication tokens. Restrict `.env` permissions (`chmod 600 .env`), keep
`data/` private (`0700` directories, `0600` files), and secure backups. Once a
Garmin session is saved in `data/tokens/`, you can remove `GARMIN_EMAIL` and
`GARMIN_PASSWORD` from `.env`. Never commit `.env`, `data/tokens/`, reports, or
the personalized `data/trainingsplan.md`. The checked-in ignore rules exclude
these paths.

## Project map
- `src/main.py` — validated startup, pipeline coordination, output, and email.
- `src/config.py` — centralized environment loading and validation.
- `src/logging_utils.py` — per-run ID/date logging context.
- `src/garmin_client.py` — Garmin login and normalized weekly data collection.
- `src/analyzer.py` — Gemini prompt, structured output validation, and retries.
- `data/trainingsplan.example.md` — starter training-plan template.

## Disclaimer
This is an independent, unofficial open-source community project and is **not**
affiliated with, endorsed, sponsored, or supported by Garmin Ltd. or its
subsidiaries. "Garmin" and "Garmin Connect" are trademarks of Garmin Ltd.

Generated analyses and training plans are for personal fitness and informational
purposes only and do **not** constitute medical or professional coaching advice.