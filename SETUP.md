# Setting up Receipts

Everything you need to run the project on your own machine. Most people only need steps 1 to 4; the rest is optional.

## 1. Requirements

- **Python 3.11 or newer** (3.11, 3.12 and 3.13 are tested in CI). Check with `python3 --version`.
- **Git**, to clone the repository.
- No API keys, accounts or database server are needed. Storage is a local SQLite file created automatically.

## 2. Get the code

```bash
git clone https://github.com/IamSaketKukatkar/receipts.git
cd receipts
```

## 3. Create a virtual environment and install

macOS / Linux:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -e .
```

Windows (PowerShell):

```powershell
py -3.12 -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -e .
```

Use `pip install -e ".[dev]"` instead if you also want to run the tests and linter.

## 4. Run it

```bash
python -m receipts serve
```

Open **http://127.0.0.1:8101** in your browser. Click one of the examples under "Or start from an example" (for example "Space race overview"), then **Audit text**.

Offline demo mode, handy for interviews or bad Wi-Fi:

```bash
python -m receipts serve --offline
```

`--offline` answers every request from recorded sources, so it works with no internet.

Other options: `--port 9000` to use a different port, `--host 0.0.0.0` to reach it from another device on your network.

The page follows your system's light or dark setting. Use the toggle in the top right to pick Light, Dark or System; the choice is remembered.

## 5. Command line (optional)

```bash
python -m receipts check --example space-race --sources demo   # audit a built-in example
python -m receipts check answer.txt                            # audit your own text file
python -m receipts record-fixtures                             # re-record demo data (needs internet)
```

## 6. Network use

Live mode calls Wikipedia, Crossref and OpenAlex (free, no keys). If they are slow or rate-limited, claims come back as *Unverifiable, source unavailable* instead of failing; use `--offline` for a guaranteed demo.

## 7. Optional: connect a language model

Not required. The LLM judge re-checks each claim against the evidence with a language model instead of the offline heuristic. It works with any OpenAI-compatible chat-completions endpoint, hosted or local. Set three environment variables before starting the server:

Hosted provider (example):

```bash
export RECEIPTS_LLM_BASE_URL=https://api.openai.com/v1
export RECEIPTS_LLM_API_KEY=your-key-here
export RECEIPTS_LLM_MODEL=gpt-4o-mini
python -m receipts serve
```

Free local model with [Ollama](https://ollama.com):

```bash
ollama pull llama3.1
ollama serve   # if it is not already running
export RECEIPTS_LLM_BASE_URL=http://localhost:11434/v1
export RECEIPTS_LLM_API_KEY=ollama
export RECEIPTS_LLM_MODEL=llama3.1
python -m receipts serve
```

On Windows PowerShell use `$env:NAME = "value"` instead of `export NAME=value`. Keys are read from the environment only and never written to disk or the cache.

## 8. All environment variables

| Variable | What it does |
|---|---|
| `RECEIPTS_LLM_BASE_URL` | Base URL of an OpenAI-compatible API (optional). |
| `RECEIPTS_LLM_API_KEY` | API key for that endpoint (optional). |
| `RECEIPTS_LLM_MODEL` | Model name to use (optional). |
| `RECEIPTS_JUDGE` | `auto` (default), `heuristic` or `llm`. `auto` uses the LLM judge only when it is configured. |
| `RECEIPTS_CACHE` | Path of the HTTP cache (default `~/.cache/receipts/http.sqlite`). |

## 9. Run the tests

```bash
pip install -e ".[dev]"
pytest
ruff check . && ruff format --check .
```

The tests never touch the network: HTTP calls are mocked or replayed from recorded fixtures.

## Troubleshooting

- **`Address already in use`**: another program is on port 8101. Run with `--port 9000`, or find it with `lsof -i :8101` (macOS/Linux).
- **`requires a different Python`** or syntax errors on install: your Python is older than 3.11. Install 3.12 from python.org or with `brew install python@3.12`, then recreate the venv.
- **`ModuleNotFoundError: No module named 'receipts'`** or an import error: activate the venv (`source .venv/bin/activate`) and run commands from inside the project folder.
- **Page looks unstyled or old after an update**: hard-refresh the browser (Cmd+Shift+R / Ctrl+F5).
