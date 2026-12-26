# BhashaBridge AI

A complete, functional **Telugu-English code-mixed speech-to-intent** web application built with **React + Vite + TypeScript + Tailwind CSS**, **FastAPI**, **modular Whisper/IndicWhisper speech recognition**, and **SQLite**.

> **Honesty & Transparency Notice**
> - **NLP Intent Classifier**: Initial version uses a transparent, deterministic `rule_based_weighted_baseline` (not a trained deep-learning model). It is modular so a trained classifier can replace it once a labeled dataset is collected.
> - **Confidence Scores**: Multi-signal heuristic uncalibrated scores — not guaranteed probabilities.
> - **Order Status Data**: Queries clearly labeled **demonstration records** in local SQLite (`sample_orders`). No external booking, courier, or ticketing services are connected.
> - **Speech Recognition**: Uses real Whisper/IndicWhisper via a modular interface (`transformers_whisper` default compatible with PyTorch CPU, optional `faster_whisper`). Never returns fabricated transcriptions.
> - **Evaluation**: Pending collection of the custom 1-hour annotated Telugu-English speech dataset. See [`dataset/README.md`](dataset/README.md) and [`evaluation/README.md`](evaluation/README.md).

---

## End-to-End Workflow

`User speaks or types → Audio validation & basic denoising → Speech recognition → Telugu-English normalization → Multi-intent splitting → Session context handling → Intent detection → Entity extraction → Heuristic confidence evaluation → Clarification if needed → Explicit user confirmation → SQLite action execution (idempotent) → Result & Request History`

---

## Architecture

```
BashaBridge/
├── backend/
│   ├── app/
│   │   ├── main.py              # FastAPI app, CORS, lifespan DB migration, error handlers
│   │   ├── config.py            # Environment-based Settings
│   │   ├── database.py          # SQLite WAL connection, migrations, demo order seeding
│   │   ├── schemas.py           # Pydantic v2 structured schemas
│   │   ├── api/routes.py        # REST endpoints
│   │   └── services/
│   │       ├── audio_processor.py   # Validation, WAV/ffmpeg decode, quality checks, basic denoise
│   │       ├── stt/                 # Modular SpeechRecognizer interface (Transformers Whisper, faster-whisper)
│   │       ├── nlp/                 # Normalizer, intent detector, entity extractor, multi-intent, confidence
│   │       ├── context_manager.py   # Session-scoped follow-ups, corrections, disambiguation
│   │       ├── action_executor.py   # Idempotent SQLite booking / order lookup / complaint execution
│   │       ├── request_service.py   # Shared text & audio pipeline orchestration
│   │       └── analytics_service.py # Real SQLite-derived stats & analytics
│   ├── migrations/001_initial.sql
│   ├── tests/
│   ├── requirements.txt
│   └── .env.example
├── frontend/
│   ├── src/
│   │   ├── pages/               # Dashboard, VoiceAssistant, RequestHistory, Analytics, Settings
│   │   ├── components/          # Layout, RequestResultCard, ConfidenceMeter, AudioQualityPanel, etc.
│   │   ├── hooks/useAudioRecorder.ts # Real MediaRecorder + Web Audio 16kHz PCM WAV export
│   │   ├── api/client.ts
│   │   └── types/api.ts
│   ├── package.json
│   └── .env.example
├── dataset/                     # 1-hour collection protocol, CSV template, schema, checklist
└── evaluation/                  # WER, Intent P/R/F1, Entity P/R/F1, noise breakdown scripts
```

---

## Supported Language Pair & Intents

- **Language pair**: Telugu-English code-mixed (Roman script + key Telugu-script terms) and English. Other languages are **not** advertised as supported.
- **Intents**:
  1. `BOOK_APPOINTMENT` — requires `date`, `time` (optional: `service_or_person`)
  2. `CHECK_ORDER_STATUS` — requires `order_id`
  3. `REGISTER_COMPLAINT` — requires `complaint_description` (optional: `order_id`, `category`)
  4. `UNKNOWN` — unsupported or ambiguous requests are never forced into an unrelated intent.

---

## Setup & Run Instructions

### Prerequisites
- Python 3.11+ (tested on Python 3.13.5, Windows AMD64)
- Node.js 18+ and npm
- Optional: `ffmpeg` on PATH (for server-side decoding of MP3/OGG/WebM/M4A file uploads; browser microphone recording automatically converts to 16 kHz mono PCM WAV in-browser!)

### 1. Backend Setup

```bash
cd backend
cp .env.example .env
# Install dependencies if not already present:
pip install -r requirements.txt

# Start the FastAPI server (runs DB migrations & seeds clearly labeled demo orders automatically):
uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

Database initialization & migrations run automatically on startup via `app.database.init_db()`, reading SQL files in `backend/migrations/`. You can also initialize manually:

```bash
cd backend
python -c "from app.database import init_db; print('Applied migrations:', init_db())"
```

### 2. Speech-to-Text Model Setup (Required for Real Voice Transcription)

Default provider: `transformers_whisper` (compatible with installed `torch` + `transformers` on CPU).

Pre-download a Whisper model once (requires internet access):

```bash
# Multilingual Whisper Small (~970 MB) — recommended baseline for Telugu-English:
python -c "from transformers import AutoProcessor, AutoModelForSpeechSeq2Seq; m='openai/whisper-small'; AutoProcessor.from_pretrained(m); AutoModelForSpeechSeq2Seq.from_pretrained(m)"

# Optional lighter model (~290 MB) for faster CPU latency (lower Telugu accuracy):
python -c "from transformers import AutoProcessor, AutoModelForSpeechSeq2Seq; m='openai/whisper-base'; AutoProcessor.from_pretrained(m); AutoModelForSpeechSeq2Seq.from_pretrained(m)"

# Optional Telugu-focused Whisper checkpoint (evaluate on code-mixed test set before relying on it):
# vasista22/whisper-telugu-base
```

To use **faster-whisper** (CTranslate2 int8 CPU speedup) instead:
```bash
pip install faster-whisper
# Set in backend/.env:
# STT_PROVIDER=faster_whisper
# STT_MODEL_NAME=small
```

### 3. Frontend Setup

```bash
cd frontend
cp .env.example .env
npm install
npm run dev
```

Open `http://localhost:5173` in your browser. Vite proxies `/api/*` requests to `http://127.0.0.1:8000`.

### 4. Running Tests

```bash
cd backend
pytest -v
```

```bash
cd frontend
npm run typecheck && npm run build
```

---

## REST API Endpoints

| Method | Path | Description |
|---|---|---|
| `GET` | `/api/health` | DB status, STT readiness, active thresholds, limits |
| `POST` | `/api/requests/process-text` | Process Telugu-English text through shared pipeline |
| `POST` | `/api/requests/process-audio` | Validate audio, basic denoise, STT, then shared pipeline |
| `POST` | `/api/audio/transcribe` | Validate audio & transcribe only for review/editing |
| `GET` | `/api/requests` | Paginated request history with intent/status filters |
| `GET` | `/api/requests/{request_id}` | Retrieve a single structured request |
| `POST` | `/api/requests/{request_id}/confirm` | Apply optional edits, validate, explicitly confirm & execute (idempotent) |
| `POST` | `/api/requests/{request_id}/clarify` | Provide missing info or rephrase |
| `POST` | `/api/requests/{request_id}/cancel` | Cancel a pending request |
| `GET` | `/api/dashboard/stats` | Real DB-derived KPI counts & intent distribution |
| `GET` | `/api/analytics` | Real operational analytics (no fabricated accuracy) |
| `GET` | `/api/demo-orders` | List demonstration sample orders |
| `GET` | `/api/records/appointments` | List booked appointments in SQLite |
| `GET` | `/api/records/complaints` | List registered complaints in SQLite |
| `DELETE` | `/api/context/{session_id}` | Clear session context |

---

## Demo Order IDs (Local Demonstration Data)

`ORD-1001`, `ORD-1002`, `ORD-1003`, `ORD-1004`, `ORD-1005`, `12345`

---

## Privacy & Security

- Microphone recordings and uploaded audio files are processed transiently and **are not permanently stored** by default.
- Upload file extension, MIME type, header magic bytes, and size limits are enforced.
- `ffmpeg` (when used) runs with a fixed argument list (`shell=False`); user input is never executed as a shell command.
- SQLite uses parameterized queries, foreign keys, WAL mode, and unique constraints to prevent duplicate execution.
