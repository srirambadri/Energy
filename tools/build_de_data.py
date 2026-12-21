#!/usr/bin/env python3
"""Build the compact JSON the German negative-price explorer runs on.

Reads the hourly ENTSO-E dataset already in this repo and writes
docs/de/data/prices.json — a few hundred KB of rounded arrays, no pandas needed
at page load.

    python3 tools/build_de_data.py

The source index is tz-naive UTC. Day boundaries are German local time, because
that is what the day-ahead market trades on, but the hourly arrays stay in UTC
order so a 23- or 25-hour DST day is exact rather than fudged: each day records
where it starts in those arrays and how many hours it has.
"""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "Price_forecasting" / "Notebook" / "TFT" / "DE_predict.pickle"
TARGET = ROOT / "docs" / "de" / "data" / "prices.json"

MW_TO_GW = 1000.0


def load() -> pd.DataFrame:
    df = pd.read_pickle(SOURCE).sort_index()
    if df.index.tz is None:
        df.index = df.index.tz_localize("UTC")
    return df


def main() -> None:
    df = load()
    local = df.tz_convert("Europe/Berlin")

    # Round once, up front, and derive everything from the rounded series. Source
    # prices are quoted to the cent so this is lossless — but rounding later would
    # not be: a price of -0.04 becomes -0.0, which is not negative, and the day
    # totals would then disagree with the hourly array the page actually plots.
    price = df["price_actual"].astype(float).round(2)
    solar = df["gen_solar"] / MW_TO_GW
    wind = df["gen_wind"] / MW_TO_GW
    other_renew = (df["gen_bio"] + df["gen_hyd_res"] + df["gen_hyd_pump"]
                   + df["gen_oth_renew"]) / MW_TO_GW
    fossil = (df["gen_gas"] + df["gen_lig"] + df["gen_coal"] + df["gen_oil"]) / MW_TO_GW
    load_gw = df["load_actual"] / MW_TO_GW

    vre = wind + solar
    share = 100 * vre / load_gw

    # Day index in local time, carrying an exact slice into the UTC-ordered arrays.
    day_key = local.index.strftime("%Y-%m-%d")
    days: dict[str, list] = {"date": [], "start": [], "len": [], "neg": [],
                             "min": [], "mean": [], "max": [], "share": []}
    position = 0
    grouped = list(pd.Series(range(len(df)), index=day_key).groupby(level=0))
    for n, (date, idx) in enumerate(grouped):
        # The series starts and ends mid-day in local time; a stub day would show
        # up as a near-empty calendar cell, so skip it (but keep the offset).
        if len(idx) < 20 and n in (0, len(grouped) - 1):
            position += len(idx)
            continue
        block = price.iloc[idx.values]
        days["date"].append(date)
        days["start"].append(int(position))
        days["len"].append(int(len(idx)))
        days["neg"].append(int((block < 0).sum()))
        days["min"].append(round(float(block.min()), 2))
        days["mean"].append(round(float(block.mean()), 2))
        days["max"].append(round(float(block.max()), 2))
        days["share"].append(round(float(share.iloc[idx.values].max()), 1))
        position += len(idx)

    negative = price < 0
    unserved = load_gw - (solar + wind + other_renew + fossil)

    stats = {
        "hours": int(len(df)),
        "days": len(days["date"]),
        "from": days["date"][0],
        "to": days["date"][-1],
        "negative_hours": int(negative.sum()),
        "negative_share_pct": round(100 * float(negative.mean()), 1),
        "negative_days": int(sum(1 for n in days["neg"] if n > 0)),
        "min_price": round(float(price.min()), 2),
        "min_price_at": local.index[int(price.values.argmin())].strftime("%Y-%m-%d %H:%M"),
        "max_price": round(float(price.max()), 2),
        "max_price_at": local.index[int(price.values.argmax())].strftime("%Y-%m-%d %H:%M"),
        "mean_price": round(float(price.mean()), 2),
        "median_price": round(float(price.median()), 2),
        "share_when_negative": round(float(share[negative].mean()), 1),
        "share_otherwise": round(float(share[~negative].mean()), 1),
        "max_share": round(float(share.max()), 1),
        # Generation here is domestic and partial: no nuclear since 2023, no
        # imports or exports, and only the categories the source reports. The
        # stack is not meant to reach load.
        "mean_unaccounted_gw": round(float(unserved.mean()), 2),
        # Inflexible plant still running while the price is below zero is the
        # other half of the story: supply that cannot get out of the way.
        "fossil_when_negative_gw": round(float(fossil[negative].mean()), 1),
        "fossil_otherwise_gw": round(float(fossil[~negative].mean()), 1),
        "fossil_min_when_negative_gw": round(float(fossil[negative].min()), 1),
    }

    payload = {
        "meta": {
            "source": "ENTSO-E transparency platform, hourly; weather from OpenWeatherMap",
            "timezone": "Europe/Berlin for dates and clock times; arrays are in UTC order",
            "units": {"price": "EUR/MWh", "generation": "GW", "load": "GW"},
            "generated_by": "tools/build_de_data.py",
        },
        "stats": stats,
        "days": days,
        "hours": {
            "price": [float(v) for v in price],   # already rounded to 2dp above
            "solar": [round(float(v), 2) for v in solar],
            "wind": [round(float(v), 2) for v in wind],
            "other": [round(float(v), 2) for v in other_renew],
            "fossil": [round(float(v), 2) for v in fossil],
            "load": [round(float(v), 2) for v in load_gw],
        },
    }

    TARGET.parent.mkdir(parents=True, exist_ok=True)
    TARGET.write_text(json.dumps(payload, separators=(",", ":")))

    size_kb = TARGET.stat().st_size / 1024
    print(f"wrote {TARGET.relative_to(ROOT)}  ({size_kb:.0f} KB)")
    for key in ("from", "to", "hours", "negative_hours", "negative_days",
                "min_price", "min_price_at", "max_price", "max_price_at",
                "share_when_negative", "share_otherwise", "max_share",
                "mean_unaccounted_gw", "fossil_when_negative_gw"):
        print(f"  {key:22s} {stats[key]}")


if __name__ == "__main__":
    main()
