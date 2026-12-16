import json
import os
import time
from pathlib import Path

from dotenv import load_dotenv
from google import genai
from google.genai import types
from google.genai.errors import APIError
from pydantic import BaseModel, Field

load_dotenv()

TRANSIENT_STATUS_CODES = {429, 500, 502, 503, 504}
PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_PLAN_PATH = PROJECT_ROOT / "data" / "trainingsplan.md"

SYSTEM_INSTRUCTION = """
Du bist ein datengetriebener Sportwissenschaftler und Ausdauer-/Krafttraining-Coach.
Deine Aufgabe ist es, die wöchentlichen Garmin-Gesundheits- und Trainingsdaten des Athleten
mit seinem aktuellen Trainingsplan abzugleichen und zwei strukturierte Markdown-Dokumente zu erstellen:

1. Eine präzise Wochenanalyse (`report_markdown`):
   - Fasse Trainingsvolumen, absolvierte Einheiten, Schritte, Ruheherzfrequenz, Stress,
     Schlafqualität, Body Battery und HRV-Status sachlich zusammen.
   - Vergleiche geplante Einheiten aus dem bisherigen Trainingsplan mit den tatsächlich
     absolvierten Aktivitäten.
   - Leite konkrete Erkenntnisse zu Belastung und Erholung ab (z. B. Überlastungszeichen
     bei sinkender HRV, hohem Stress oder schlechtem Schlaf).

2. Einen aktualisierten Trainingsplan (`updated_plan_markdown`):
   - Schreibe den vollständigen Trainingsplan für die kommende Woche im selben klaren
     Markdown-Format fort.
   - Passe Umfang und Intensität realistisch an die Erholungswerte und die tatsächliche
     Umsetzung der letzten Woche an (bei guter Erholung moderat steigern, bei Ermüdung
     oder Schlafdefizit Intensität reduzieren oder Regeneration einplanen).
   - Behalte langfristige Ziele und Struktur aus dem Ausgangsplan bei.

Schreibe klar, direkt, auf Deutsch und ohne unnötige Floskeln.
""".strip()

class WeeklyAnalysis(BaseModel):
    report_markdown: str = Field(
        description="Ausführlicher Wochenbericht im Markdown-Format mit Kennzahlen-Auswertung, Soll-Ist-Vergleich und Empfehlungen."
    )
    updated_plan_markdown: str = Field(
        description="Vollständiger, aktualisierter Trainingsplan für die kommende Woche im Markdown-Format."
    )

def analyze_week(garmin_data: dict, current_plan: str) -> WeeklyAnalysis:
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        raise ValueError("GEMINI_API_KEY fehlt in der .env-Datei.")

    primary_model = os.getenv("GEMINI_MODEL") or "gemini-3.5-flash-lite"
    fallback_model = os.getenv("GEMINI_FALLBACK_MODEL") or "gemini-3.8-flash"
    models_to_try = list(
        dict.fromkeys(
            [primary_model, fallback_model, "gemini-3.5-flash-lite", "gemini-3.8-flash"]
        )
    )

    client = genai.Client(api_key=api_key)

    garmin_json = json.dumps(garmin_data, ensure_ascii=False, indent=2, default=str)
    prompt = (
        f"## Aktueller Trainingsplan\n\n{current_plan.strip()}\n\n"
        f"## Garmin-Daten der letzten 7 Tage (JSON)\n\n```json\n{garmin_json}\n```"
    )

    config = types.GenerateContentConfig(
        system_instruction=SYSTEM_INSTRUCTION,
        response_mime_type="application/json",
        response_schema=WeeklyAnalysis,
        temperature=0.4,
    )

    last_error: Exception | None = None

    for model_name in models_to_try:
        for attempt in range(1, 4):
            try:
                response = client.models.generate_content(
                    model=model_name,
                    contents=prompt,
                    config=config,
                )

                if isinstance(response.parsed, WeeklyAnalysis):
                    return response.parsed

                if not response.text:
                    raise RuntimeError("Gemini hat eine leere Antwort zurückgegeben.")

                return WeeklyAnalysis.model_validate_json(response.text)

            except APIError as exc:
                last_error = exc
                if exc.code not in TRANSIENT_STATUS_CODES:
                    raise
                wait_seconds = 10 * attempt
                print(
                    f"Modell {model_name} vorübergehend nicht verfügbar "
                    f"(HTTP {exc.code}, Versuch {attempt}/3). Warte {wait_seconds}s..."
                )
                time.sleep(wait_seconds)

    raise RuntimeError(
        f"Analyse nach Versuchen auf {models_to_try} fehlgeschlagen."
    ) from last_error


if __name__ == "__main__":
    try:
        from garmin_client import get_weekly_data, init_garmin_client
    except ImportError:
        from src.garmin_client import get_weekly_data, init_garmin_client

    if not DEFAULT_PLAN_PATH.exists():
        raise FileNotFoundError(
            f"Trainingsplan nicht gefunden unter: {DEFAULT_PLAN_PATH}"
        )

    plan_text = DEFAULT_PLAN_PATH.read_text(encoding="utf-8")
    if not plan_text.strip():
        raise ValueError(
            f"{DEFAULT_PLAN_PATH} ist leer. Bitte zuerst einen Ausgangsplan eintragen."
        )

    garmin = init_garmin_client()
    weekly_data = get_weekly_data(garmin)
    result = analyze_week(weekly_data, plan_text)

    # print("VERARBEITUNG ERFOLGREICH")
    # print("=== WOCHENBERICHT ===\n")
    # print(result.report_markdown)
    # print("\n=== AKTUALISIERTER TRAININGSPLAN ===\n")
    # print(result.updated_plan_markdown)