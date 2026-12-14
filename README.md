# J.A.R.V.I.S. — Personal AI Assistant for Windows

A modern, voice- and text-controlled Personal AI Assistant for Windows built with Python, CustomTkinter, Google Gemini API (`google-genai`), SQLite, SpeechRecognition, pyttsx3/SAPI5, and PyAutoGUI.

---

## Project Architecture

```text
personal_ai_assistant/
├── main.py                  # Application entry point & module wiring
├── config.py                # Environment variable & runtime configuration loader
├── assistant/
│   ├── __init__.py
│   ├── brain.py             # Google Gemini API integration with personal memory context
│   ├── voice.py             # Thread-safe pyttsx3 TTS (English & Hindi support)
│   ├── listener.py          # Non-blocking SpeechRecognition + Wake-Word listener
│   ├── memory.py            # Thread-safe SQLite CRUD for profile, notes, tasks & chat
│   ├── automation.py        # Windows app, website, file, volume, & script automation
│   └── commands.py          # Natural-language command router & confirmation flow
├── gui/
│   ├── __init__.py
│   └── dashboard.py         # Futuristic dark CustomTkinter UI + Memory Manager
├── database/
│   └── memory.db            # SQLite database (auto-created on first run)
├── scripts/
│   └── hello_jarvis.py      # Approved Python script directory
├── assets/
│   └── jarvis_icon.png      # Application icon
├── requirements.txt
├── .env.example
└── README.md
```

---

## Features

- **Voice & Text Interaction**: Push-to-talk Mic button, continuous `"Hey JARVIS"` wake-word mode, and text chat.
- **Bilingual Support**: Understands and speaks **English** and **Hindi** (`Auto`, `English`, or `Hindi` selector).
- **AI Intelligence**: Coding help (Python & C), DSA explanations, AIML/ML concepts, debugging, study help, and general Q&A via OpenAI API.
- **Personal Memory (SQLite)**: Remembers your name, preferences, conversation history, notes, and tasks/reminders. View, add, edit, or delete memories anytime in the **Memory Manager**.
- **Windows Automation**:
  - Open/close apps (`VS Code`, `Notepad`, `Calculator`, `Chrome`, `Edge`, `Explorer`, etc.)
  - Open websites (`Google`, `YouTube`, `Gmail`, `GitHub`) or run web searches
  - Search files & folders across Desktop, Documents, Downloads, and workspace
  - Tell current date & time, check CPU/RAM/battery status, take screenshots
  - Control system volume (`volume up`, `volume down`, `mute`, `set volume to 60`)
  - Run approved Python scripts inside `scripts/`
  - **Safety Confirmation**: Asks for confirmation before closing apps, power actions (lock/sleep/restart/shutdown), clearing chat history, or running scripts.

---

## Installation Instructions (Windows)

### 1. Open the project folder in PowerShell or VS Code Terminal

```powershell
cd "e:\AI Assistant\personal_ai_assistant"
```

### 2. Create and activate a Python virtual environment

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```

*(If PowerShell blocks script activation, run `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once.)*

### 3. Install dependencies

```powershell
pip install -r requirements.txt
```

> **Note on PyAudio & Python 3.14+:** Prebuilt `PyAudio` wheels on PyPI target Python 3.13 and earlier. On Python 3.14+, `requirements.txt` automatically installs `sounddevice` (with bundled PortAudio) as a seamless drop-in microphone backend so no C++ compiler is needed.

### 4. Configure your Google Gemini API key (Free Tier)

1. Get a free API key from [Google AI Studio](https://aistudio.google.com/apikey).
2. Copy `.env.example` to `.env`:
   ```powershell
   Copy-Item .env.example .env
   ```
3. Open `.env` and replace `your_gemini_api_key_here` with your real Gemini API key:
   ```env
   GEMINI_API_KEY=AIza...
   GEMINI_MODEL=gemini-3.5-flash
   ```
   *(Never commit `.env` or hardcode API keys in Python files.)*

---

## How to Run in VS Code

1. Open **VS Code** (`code "e:\AI Assistant\personal_ai_assistant"`).
2. Press `Ctrl + Shift + P` → type **Python: Select Interpreter** → choose `.\.venv\Scripts\python.exe`.
3. Open `main.py` and click the **Run Python File (▶)** button in the top-right corner, or run in the integrated terminal:
   ```powershell
   python main.py
   ```

---

## Example Voice & Text Commands

- `"Hey JARVIS, what is the current time?"`
- `"My name is Aarav"` / `"What is my name?"`
- `"Open VS Code"` / `"Open YouTube"` / `"Search Google for binary search in C"`
- `"Remind me to revise dynamic programming at 7 PM"` / `"Show my tasks"`
- `"Note down my exam is on Monday"` / `"Show my notes"`
- `"Find file resume"` / `"Set volume to 50"` / `"Take a screenshot"`
- `"Run script hello_jarvis.py"` *(asks confirmation)*
- `"Close Notepad"` *(asks confirmation)*
- `"Explain quicksort in Python with time complexity"`

---

## Mobile PWA & Cloud Deployment (Render + Vercel)

JARVIS includes a responsive HTML/CSS/JS Progressive Web App (`frontend/`) powered by FastAPI (`server.py`, `backend/api.py`):

### Run Web App Locally
```powershell
.\.venv\Scripts\uvicorn.exe server:app --host 0.0.0.0 --port 8000
```
Open `http://localhost:8000` in Chrome or Edge.

### Deploy Backend on Render (HTTPS)
1. Push this repo to GitHub (`GovindKum2006/personal-ai-assistant`).
2. In **Render** → **New +** → **Blueprint** (or **Web Service**) → select `personal-ai-assistant`.
3. Render reads `render.yaml` (`pip install -r requirements-cloud.txt` and `uvicorn server:app --host 0.0.0.0 --port $PORT`).
4. Add environment variables in Render Dashboard: `GEMINI_API_KEY` (and optional `BACKUP_AI_API_KEY`).
5. Copy your live Render URL, e.g. `https://jarvis-ai-backend.onrender.com`.

### Deploy Frontend PWA on Vercel (HTTPS for Android)
1. In **Vercel** → **Add New Project** → import `personal-ai-assistant` (uses `vercel.json` with `outputDirectory: "frontend"`).
2. Deploy to get your public HTTPS URL (e.g. `https://personal-ai-assistant.vercel.app`).
3. Open that URL on your Android phone in **Chrome**, tap **⚙ Settings** → paste your Render HTTPS backend URL → **Test Connection** → **Save & Apply** (or visit `https://your-vercel-url/?api=https://your-render-url`).
4. Tap **📲 Install JARVIS App** (or Chrome menu → **Add to Home screen**) to install JARVIS as a native-like Android PWA!
