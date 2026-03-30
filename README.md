# Comprehensive Data-Ingestion Service

A production-grade mini pipeline and web dashboard that automates the ingestion, analysis, and management of data streams from structural (financial) and unstructured (generic) datasets.

- **Listens & Accepts** `.xlsx` and `.csv` files via FTP/SFTP, local watchers, and seamless drag-and-drop web UI uploads.
- **Processes** data using Pandas + Polars LazyFrame, transforming schemas dynamically to ensure successful ingestion.
- **Persists** results using highly versioned Pickle binaries and Postgres `pgvector` indexed databases.
- **Exposes** an interactive Django MVT web dashboard with data-preview panels and rapid delete options.
- **Answers** deep analytic queries using an integrated LangChain/LangGraph context-aware LLM QA bot.

---

## What's New? 🔥
- **Universal File Upload**: Added explicit `.csv` support along with direct file capability on the Django trigger Dashboard.
- **Schema-Agnostic Ingestion Engine**: Dynamically identifies non-financial datasets (e.g., Housing properties) and securely maps them to standard financial fields on the fly (`price` → `amount`, etc.), preventing schema-validation crashes and enabling Polars analytics across *any* generic tabular structure.
- **Data Previews & Deletions**: 1-click **View Data** allows you to peek into the first 100 raw dataframe rows natively unpacked from the generated `.pkl`. 1-click **Delete** securely purges database traces and local binary files simultaneously.

---

## Project Structure

```text
task_python/
├── manage.py                      ← Django entry point
├── data_ingestion/                ← Django settings package
│   ├── settings.py                ← All config (env-driven)
│   ├── urls.py
│   └── wsgi.py
├── ingestion/                     ← Django app (E)
│   ├── models.py                  ← ProcessedFile model
│   ├── views.py                   ← dashboard / trigger / ask_qa / view_data / delete
│   ├── urls.py
│   ├── admin.py
│   ├── management/commands/
│   │   └── run_pipeline.py        ← CLI management command
│   └── templates/ingestion/
│       ├── dashboard.html         ← metrics dashboard w/ Delete & View controls
│       ├── view_data.html         ← html layout for unpacking pickled pandas frames
│       └── trigger.html           ← file-trigger & upload form
├── pipeline/
│   ├── excel_reader.py            ← A: Pandas generic ingest + robust schema mapper
│   ├── polars_analytics.py        ← B: Polars LazyFrame 7-day-rolling pipeline
│   ├── pickle_store.py            ← C: versioned Pickle persistence
│   ├── postgres_store.py          ← D: Postgres + pgvector 
│   └── langchain_qa.py            ← H: LangChain/LangGraph QA
├── listener/
│   └── ftp_listener.py            ← F: FTP/SFTP/local CSV & Excel watcher
├── synthetic/
│   └── generate_data.py           ← create sample_data.xlsx
├── tests/
│   ├── test_schema_validation.py  ← schema validation coverage
│   ├── test_rolling_metric.py     ← 6 rolling-sum tests
│   └── test_idempotency.py        ← file hash idempotency tests
├── scripts/
│   └── setup_and_run.sh           ← G: full environment setup shell script
├── conftest.py                    ← shared pytest fixtures
├── pytest.ini
├── requirements.txt
└── .env.example
```

---

## Quick Start

### 1. Install dependencies

```bash
python -m venv .venv
# Windows:
.venv\Scripts\activate
# macOS/Linux:
source .venv/bin/activate

pip install -r requirements.txt
```

### 2. Configure environment

```bash
cp .env.example .env
# Edit .env — see variables below
```

### 3. Apply migrations & generate sample data

```bash
python manage.py migrate
python synthetic/generate_data.py       # → creates sample_data.xlsx
```

### 4. Start the server

```bash
python manage.py runserver              # http://127.0.0.1:8000/
```

### 5. Access the Web UI (Recommended Demo)

- Open `http://127.0.0.1:8000/trigger/`
- **Upload** an Excel or CSV directly from your local machine using the File picker or enter an absolute path.
- Monitor your ingestion on the Dashboard. 
- Try clicking **View Data** to peek at the internal Pandas structure!

### 6. Run a pipeline from the CLI

```bash
python manage.py run_pipeline "Housing (1).csv"
```
You'll instantly see generic arrays getting parsed, mapped to time-series analytics implicitly, successfully saved, and evaluated by the Langchain QA node.

### 7. Start the file listener

```bash
python listener/ftp_listener.py
# Drop .xlsx or .csv files into incoming/ or watch_dir/ → automatically ingested!
```

---

## Component Details

### A — Agnostic File Parsing (`pipeline/excel_reader.py`)
Reads Excel and CSV using `pandas`. Features dynamic schema validation. Rather than throwing standard exception errors, missing transaction dimensions (ID, Datetime, Account) are algorithmically mapped on the fly from generic alternatives to ensure deep analytics modules don't crash.

### B — Polars LazyFrame Analytics (`pipeline/polars_analytics.py`)
Memory-safe Lazy pipeline:  
1. **filter** — remove negative anomalies.  
2. **group_by** — compute rolling 7-day transaction metrics seamlessly optimized using Multithreaded Rust.
3. **join** — enrich base schema gracefully omitting metrics when generic mapping overrides logic.

### C — Distributed Persistence (`pipeline/pickle_store.py`)
Versioned robust generation via: `processed_df_YYYYMMDD_HHMMSS_<uuid8>.pkl`.  Loaded automatically via the UI endpoints and verified heavily against tampering via hard SHA-256 data envelope checksums.

### D — Vector Database Layer (`pipeline/postgres_store.py`)
Injects `vector(384)` embedded nodes via Postgres + pgvector indexing algorithm `ivfflat`. Employs deterministic text hashing. Automatically degrades down gracefully to localized logging mode when backend Docker pods are unavailable.

### E — Django Web Core (`ingestion/`)
- `GET /` — Aggregated Dashboard statistics overview with one-click actions.
- `GET/POST /trigger/` — Universal direct file upload capability.
- `GET /data/<id>` — Reads encoded dataset from local Pickle storage into browser-native styled HTML tables.
- `POST /delete/<id>` — Secure cascading deletion.
- `POST /ask/` — Integrated LangChain analytic prompt input gateway endpoint.

### H — Financial QA Agent (`pipeline/langchain_qa.py`)
LangGraph `StateGraph` powered analytical node. Reconstructs analytical context directly from recent DB Pickles + Polars outputs. Uses local rule-based mathematical matching fallback if missing `OPENAI_API_KEY`, expertly answering:
- *"top 5 accounts by 7-day spike"*
- *"summarize anomalies"*
- *"give me a summary"*
