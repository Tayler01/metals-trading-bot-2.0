"""Fetch April 2026 1-second data for MGC and SIL from Databento."""

from pathlib import Path
import os

import databento as db


REPO_ROOT = Path(__file__).resolve().parents[1]
OUTPUT_DIR = REPO_ROOT / "results"
ENV_CANDIDATES = (
    REPO_ROOT / "config" / ".env",
    REPO_ROOT / ".env",
)


def load_env() -> None:
    """Load the first repo-level .env file that exists without overwriting shell vars."""
    for env_path in ENV_CANDIDATES:
        if not env_path.exists():
            continue

        with env_path.open() as env_file:
            for line in env_file:
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    key, value = line.split("=", 1)
                    os.environ.setdefault(key.strip(), value.strip())
        return


def fetch_range(client: db.Historical, symbol: str, output_name: str) -> None:
    print(f"Fetching {symbol} April 1-12, 2026 (1-second OHLCV)...")
    data = client.timeseries.get_range(
        dataset="GLBX.MDP3",
        symbols=[symbol],
        schema="ohlcv-1s",
        start="2026-04-01T00:00:00",
        end="2026-04-13T00:00:00",
        stype_in="raw_symbol",
    )
    df = data.to_df()
    output_path = OUTPUT_DIR / output_name
    df.to_parquet(output_path)
    print(f"  {symbol}: {len(df):,} bars, {df.index[0]} to {df.index[-1]}")
    print(f"  Saved to {output_path}")


def main() -> None:
    load_env()
    key = os.environ.get("DATABENTO_API_KEY", "")
    if not key:
        raise RuntimeError(
            "DATABENTO_API_KEY is not set. Export it in your shell or place it in config/.env."
        )

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    client = db.Historical(key=key)

    fetch_range(client, "MGCM6", "mgc_april_1s.parquet")
    fetch_range(client, "SILK6", "sil_april_1s.parquet")
    print("\nDone! Both datasets saved.")


if __name__ == "__main__":
    main()
