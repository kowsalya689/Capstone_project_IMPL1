# Windows PowerShell: build everything (data -> validation -> SQLite -> documents -> vector index). Safe to re-run.
$ErrorActionPreference = "Stop"
Set-Location (Split-Path -Parent $PSScriptRoot)
python scripts/generate_synthetic_data.py
python scripts/validate_data.py
python scripts/build_database.py
python scripts/generate_documents.py
python -c "from shared import rag_service as r; print(r.ingest())"
