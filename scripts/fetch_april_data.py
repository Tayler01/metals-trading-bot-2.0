"""Fetch April 2026 1-second data for MGC and SIL from Databento."""
import databento as db
import os
import sys

# Load env
env_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "metals_unified_bot", ".env")
if os.path.exists(env_path):
    with open(env_path) as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip())

key = os.environ.get("DATABENTO_API_KEY", "")
print(f"Databento key: {key[:10]}...")

client = db.Historical(key=key)

# Fetch MGC April data
print("Fetching MGC April 1-12, 2026 (1-second OHLCV)...")
mgc_data = client.timeseries.get_range(
    dataset="GLBX.MDP3",
    symbols=["MGC.FUT"],
    schema="ohlcv-1s",
    start="2026-04-01T00:00:00",
    end="2026-04-13T00:00:00",
    stype_in="parent",
)
mgc_df = mgc_data.to_df()
print(f"  MGC: {len(mgc_df):,} bars, {mgc_df.index[0]} to {mgc_df.index[-1]}")
mgc_df.to_parquet("results/mgc_april_1s.parquet")
print("  Saved to results/mgc_april_1s.parquet")

# Fetch SIL April data
print("Fetching SIL April 1-12, 2026 (1-second OHLCV)...")
sil_data = client.timeseries.get_range(
    dataset="GLBX.MDP3",
    symbols=["SIL.FUT"],
    schema="ohlcv-1s",
    start="2026-04-01T00:00:00",
    end="2026-04-13T00:00:00",
    stype_in="parent",
)
sil_df = sil_data.to_df()
print(f"  SIL: {len(sil_df):,} bars, {sil_df.index[0]} to {sil_df.index[-1]}")
sil_df.to_parquet("results/sil_april_1s.parquet")
print("  Saved to results/sil_april_1s.parquet")

print("\nDone! Both datasets saved.")
