import json
import os
from datetime import datetime, timezone, timedelta
import requests

DATA_FILE = os.path.join(os.path.dirname(os.path.dirname(__file__)), "data.json")
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
}


def fetch_usd_cny():
    """Fetch live USD/CNY exchange rate from free public APIs."""
    urls = [
        ("https://open.er-api.com/v6/latest/USD", lambda d: d["rates"]["CNY"]),
        ("https://api.frankfurter.app/latest?from=USD&to=CNY", lambda d: d["rates"]["CNY"]),
    ]
    for url, parser in urls:
        try:
            r = requests.get(url, headers=HEADERS, timeout=12)
            r.raise_for_status()
            val = float(parser(r.json()))
            if 5.0 < val < 10.0:
                return round(val, 4)
        except Exception as e:
            print(f"[WARN] FX fetch failed from {url}: {e}")
    return None


def fetch_lbma_gold_usd():
    """Fetch international spot gold price (USD/oz)."""
    try:
        r = requests.get("https://data-asg.goldprice.org/dbXRates/USD", headers=HEADERS, timeout=12)
        r.raise_for_status()
        items = r.json().get("items", [])
        if items and "xauPrice" in items[0]:
            val = float(items[0]["xauPrice"])
            if 1000 < val < 20000:
                return round(val, 2)
    except Exception as e:
        print(f"[WARN] International gold fetch failed: {e}")
    return None


def fetch_sge_au9999_rmb():
    """Fetch SGE Au99.99 price (RMB/g) via EastMoney public quote endpoint."""
    try:
        url = "https://push2.eastmoney.com/api/qt/stock/get?secid=118.AU9999&fields=f43,f60"
        r = requests.get(url, headers=HEADERS, timeout=12)
        r.raise_for_status()
        data = r.json().get("data") or {}
        raw = data.get("f43") or data.get("f60")
        if raw and raw != "-":
            val = float(raw) / 100.0
            if 200 < val < 5000:
                return round(val, 2)
    except Exception as e:
        print(f"[WARN] SGE Au99.99 fetch failed: {e}")
    return None


def main():
    with open(DATA_FILE, "r", encoding="utf-8") as f:
        payload = json.load(f)

    latest = payload["latest"]
    updated = False

    fx = fetch_usd_cny()
    if fx is not None:
        latest["usd_cny"] = fx
        updated = True
        print(f"[OK] USD/CNY = {fx}")

    lbma = fetch_lbma_gold_usd()
    if lbma is not None:
        latest["lbma_usd"] = lbma
        updated = True
        print(f"[OK] XAU/USD = {lbma}")

    sge = fetch_sge_au9999_rmb()
    if sge is not None:
        latest["sge_rmb"] = sge
        updated = True
        print(f"[OK] SGE Au99.99 = {sge} RMB/g")
    elif lbma is not None and latest.get("usd_cny"):
        est_sge = round(lbma * latest["usd_cny"] / 31.1035 * 1.005, 2)
        latest["sge_rmb"] = est_sge
        updated = True
        print(f"[FALLBACK] Estimated SGE Au99.99 = {est_sge} RMB/g")

    if updated:
        tz_cn = timezone(timedelta(hours=8))
        payload["updated_at"] = datetime.now(tz_cn).strftime("%Y-%m-%d %H:%M (UTC+8)")
        with open(DATA_FILE, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)
        print("[DONE] data.json updated successfully.")
    else:
        print("[INFO] No new data fetched; keeping existing data.json unchanged.")


if __name__ == "__main__":
    main()
