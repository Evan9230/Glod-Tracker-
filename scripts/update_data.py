import json
import os
from datetime import datetime, timezone, timedelta
import requests

DATA_FILE = os.path.join(os.path.dirname(os.path.dirname(__file__)), "data.json")
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
}


def fetch_usd_cny():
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


def fetch_sge_klines(limit=250):
    """Fetch SGE Au99.99 daily K-lines to compute MA120, MA200, and RSI14."""
    try:
        url = (
            "https://push2his.eastmoney.com/api/qt/stock/kline/get"
            f"?secid=118.AU9999&fields1=f1,f2,f3,f4,f5,f6&fields2=f51,f52,f53,f54,f55,f56"
            f"&klt=101&fqt=0&end=20500101&lmt={limit}"
        )
        r = requests.get(url, headers=HEADERS, timeout=15)
        r.raise_for_status()
        klines = (r.json().get("data") or {}).get("klines") or []
        parsed = []
        for row in klines:
            parts = row.split(",")
            if len(parts) >= 3:
                dt = parts[0]
                close = float(parts[2])
                if close > 5000:
                    close = close / 100.0
                if 200 < close < 5000:
                    parsed.append({"date": dt, "close": round(close, 2)})
        return parsed
    except Exception as e:
        print(f"[WARN] SGE klines fetch failed: {e}")
        return []


def calc_rsi(closes, period=14):
    if len(closes) < period + 1:
        return None
    deltas = [closes[i] - closes[i - 1] for i in range(1, len(closes))]
    gains = [max(d, 0.0) for d in deltas]
    losses = [max(-d, 0.0) for d in deltas]
    avg_gain = sum(gains[:period]) / period
    avg_loss = sum(losses[:period]) / period
    for i in range(period, len(deltas)):
        avg_gain = (avg_gain * (period - 1) + gains[i]) / period
        avg_loss = (avg_loss * (period - 1) + losses[i]) / period
    if avg_loss == 0:
        return 100.0
    rs = avg_gain / avg_loss
    return round(100.0 - (100.0 / (1.0 + rs)), 1)


def main():
    with open(DATA_FILE, "r", encoding="utf-8") as f:
        payload = json.load(f)

    latest = payload.setdefault("latest", {})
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

    klines = fetch_sge_klines(250)
    if len(klines) >= 20:
        closes = [k["close"] for k in klines]
        ma120 = round(sum(closes[-120:]) / min(len(closes), 120), 2)
        ma200 = round(sum(closes[-200:]) / min(len(closes), 200), 2)
        rsi14 = calc_rsi(closes, 14)
        payload["technicals"] = {
            "ma120": ma120,
            "ma200": ma200,
            "rsi14": rsi14,
            "last_kline_date": klines[-1]["date"],
            "sample_days": len(klines),
        }
        payload["history_daily"] = klines[-120:]
        updated = True
        print(f"[OK] Technicals: MA120={ma120}, MA200={ma200}, RSI14={rsi14}")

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
