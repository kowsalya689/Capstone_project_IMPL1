"""List every CSV under a folder: rows, columns, dtypes, missing values, duplicates, sample rows.
Run: python scripts/inspect_datasets.py [folder]   (default data/raw/synthetic; use data/raw/public for downloads)"""
import sys
from pathlib import Path
import pandas as pd
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from shared import config

folder = Path(sys.argv[1]) if len(sys.argv) > 1 else config.DATA_DIR / "raw" / "synthetic"
files = sorted(folder.glob("*.csv"))
if not files:
    print(f"No CSV files in {folder}. For public data: manual download required (see data/README.md).")
for f in files:
    df = pd.read_csv(f)
    print(f"\n=== {f.name}: {len(df)} rows, {df.shape[1]} columns, duplicate rows={int(df.duplicated().sum())}")
    miss = df.isna().sum(); miss = miss[miss > 0]
    print("columns/dtypes:", dict(df.dtypes.astype(str)))
    print("missing:", dict(miss) if len(miss) else "none")
    print(df.head(2).to_string(index=False))
