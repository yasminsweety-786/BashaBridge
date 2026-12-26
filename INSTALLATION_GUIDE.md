# BhashaBridge AI — Installation Guide (For New Users)

This guide explains how anyone can install, configure, run, and verify **BhashaBridge AI** on their own Windows, macOS, or Linux computer.

---

## 1. Prerequisites

Install these before starting:

- **Python 3.11 or newer** — verify with `python --version` (or `python3 --version` on macOS/Linux)
- **Node.js 18 or newer** (includes `npm`) — verify with `node -v` and `npm -v`
- **Internet connection** (first-time setup only, to install packages and download a speech model)
- **Optional:** `ffmpeg` on `PATH` — only needed if uploading `MP3`, `OGG`, `WebM`, `M4A`, or `FLAC` files. In-browser microphone recording exports `.wav` automatically and works without `ffmpeg`.

---

## 2. Get the Project Folder

Clone the repository (or unzip the shared project archive) and open a terminal inside the `BashaBridge` root folder:

```bash
git clone <your-repo-url>
cd BashaBridge
```

---

## 3. Set Up the Backend (FastAPI + SQLite)

### Windows (PowerShell)
```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
Copy-Item .env.example .env
```

### macOS / Linux
```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -r requirements.txt
cp .env.example .env
```

> **Database setup:** SQLite tables and sample demonstration orders (`ORD-1001` to `ORD-1005`) are created **automatically** the first time the backend starts. No separate database server is required.
>
> *(Optional manual init)*: `python -c "from app.database import init_db; print(init_db())"`

---

## 4. Download a Speech Recognition Model

With your backend virtual environment still active, download **one** Whisper model:

### Option A — Lighter & faster on CPU (`openai/whisper-base`, ~290 MB)
```bash
python -c "from transformers import AutoProcessor, AutoModelForSpeechSeq2Seq; m='openai/whisper-base'; AutoProcessor.from_pretrained(m); AutoModelForSpeechSeq2Seq.from_pretrained(m)"
```
Set in `backend/.env`:
```env
STT_PROVIDER=transformers_whisper
STT_MODEL_NAME=openai/whisper-base
```

### Option B — Better Telugu-English accuracy (`openai/whisper-small`, ~970 MB)
```bash
pip install hf_xet
python -c "from transformers import AutoProcessor, AutoModelForSpeechSeq2Seq; m='openai/whisper-small'; AutoProcessor.from_pretrained(m); AutoModelForSpeechSeq2Seq.from_pretrained(m)"
```
Set in `backend/.env`:
```env
STT_PROVIDER=transformers_whisper
STT_MODEL_NAME=openai/whisper-small
```

### Option C — Optional `faster-whisper` (faster CPU inference)
```bash
pip install faster-whisper
```
Set in `backend/.env`:
```env
STT_PROVIDER=faster_whisper
STT_MODEL_NAME=small
```

> **External APIs (Optional):** All `EXTERNAL_*_API_URL` and `EXTERNAL_*_API_KEY` values in `backend/.env` can be left blank. Without partner API credentials, external ordering/booking actions honestly report `NOT_CONNECTED` and provide official web/app handoff links instead of fake bookings. Never commit API keys or `.env` files to Git.

---

## 5. Set Up the Frontend (React + Vite + TypeScript)

Open a terminal inside `BashaBridge/frontend`:

### Windows (PowerShell)
```powershell
cd frontend
Copy-Item .env.example .env
npm install
```

### macOS / Linux
```bash
cd frontend
cp .env.example .env
npm install
```

Confirm `frontend/.env` points to the backend:
```env
VITE_API_BASE_URL=http://127.0.0.1:8000
```

---

## 6. Run the Application

Keep **two terminals** open at the same time:

### Terminal 1 — Backend API (`http://127.0.0.1:8000`)
Activate the backend virtual environment, then from the `BashaBridge` root folder run:

- **Windows (PowerShell):**
  ```powershell
  .\backend\.venv\Scripts\Activate.ps1
  uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000 --reload
  ```
- **macOS / Linux:**
  ```bash
  source backend/.venv/bin/activate
  uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000 --reload
  ```

### Terminal 2 — Frontend Web App (`http://127.0.0.1:5173`)
```bash
cd frontend
npm run dev -- --host 127.0.0.1 --port 5173
```

---

## 7. Open & Verify

1. Check backend status: open `http://127.0.0.1:8000/api/health` (should show `"status": "ok"` and `"stt_available": true`).
2. Open the **web application** at **`http://127.0.0.1:5173/`** *(not port `8000`, which is the API server only)*.
3. Try a quick test in **Voice Assistant**:
   - Text: `"Naaku tomorrow 10 AM ki appointment book cheyyali."`
   - Demo order lookup: `"My order ORD-1001 status enti?"`
   - Voice: Click **Open Mic Recorder** → **Start Recording** → speak → **Stop Recording** → **Transcribe & Send**.

---

## 8. Run Automated Tests (Optional)

**Backend tests** (with `.venv` active, from project root):
```bash
pytest -v backend/tests
```

**Frontend typecheck & production build** (from `frontend/`):
```bash
npm run typecheck
npm run build
```

---

## 9. Troubleshooting

| Problem | Solution |
|---|---|
| `python` not found | Install Python 3.11+ (on Windows, check **Add Python to PATH** during install). On macOS/Linux, use `python3`. |
| PowerShell blocks `Activate.ps1` | Run `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`, then retry activating `.venv`. |
| Model download times out | Install `hf_xet` (`pip install hf_xet`) and rerun the download, or use `openai/whisper-base`. |
| API page / JSON shown in browser | Open **`http://127.0.0.1:5173/`** for the UI (`:8000` is the backend API only). |
| `stt_available: false` in `/api/health` | Verify `STT_MODEL_NAME` in `backend/.env` matches the model you downloaded and restart the backend. |
| Microphone records silence (`RMS=0.00000`) | Allow browser mic permission, check OS sound input/mute, and select the active mic inside **Open Mic Recorder**. |
| Popup blocked for Swiggy / Flipkart links | Allow pop-ups for `http://127.0.0.1:5173` in your browser address bar, or click the **Open** link in chat. |
| Non-WAV file upload fails | Install `ffmpeg` on `PATH`, or upload a `.wav` file. |
| First audio request feels slow | Normal on CPU — Whisper loads into memory on the first transcription request and stays fast afterward. |

---

## Important Notes

- Microphone recordings are processed temporarily and are **not permanently saved** by default.
- Local order records (`ORD-1001`–`ORD-1005`) are **demonstration data** stored in SQLite.
- External food/travel/shopping websites run on separate origins; a browser web app cannot control third-party sites or automate payments inside them.
