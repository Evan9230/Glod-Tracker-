import csv
import io
import json
import os
import time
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


def fetch_sge_klines(klt=101, limit=250):
    """Fetch SGE Au99.99 K-lines (klt=101 daily, klt=103 monthly)."""
    try:
        url = (
            "https://push2his.eastmoney.com/api/qt/stock/kline/get"
            f"?secid=118.AU9999&fields1=f1,f2,f3,f4,f5,f6&fields2=f51,f52,f53,f54,f55,f56"
            f"&klt={klt}&fqt=0&end=20500101&lmt={limit}"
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
        print(f"[WARN] SGE klines (klt={klt}) fetch failed: {e}")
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


def compute_yoy(monthly):
    yoy = {}
    for ym, val in sorted(monthly.items()):
        y, m = int(ym[:4]), int(ym[5:7])
        prev_ym = f"{y - 1:04d}-{m:02d}"
        if prev_ym in monthly and monthly[prev_ym] != 0:
            yoy[ym] = round((val / monthly[prev_ym] - 1.0) * 100.0, 2)
    return yoy


def fetch_fred_yoy(series_id):
    """Download recent 12 years from FRED CSV with retries and compute monthly YoY %."""
    url = f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={series_id}&cosd=2014-01-01"
    fred_headers = {
        "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36",
        "Accept": "text/csv,text/plain,*/*",
    }
    for attempt in range(1, 3):
        try:
            r = requests.get(url, headers=fred_headers, timeout=40)
            r.raise_for_status()
            if "<!DOCTYPE" in r.text[:200] or "<html" in r.text[:200].lower():
                raise ValueError("FRED returned HTML instead of CSV")
            reader = csv.reader(io.StringIO(r.text))
            next(reader, None)
            monthly = {}
            for row in reader:
                if len(row) >= 2 and row[1] not in ("", "."):
                    ym = row[0][:7]
                    monthly[ym] = float(row[1])
            yoy = compute_yoy(monthly)
            if yoy:
                print(f"[OK] FRED {series_id}: {len(yoy)} months")
                return yoy
        except Exception as e:
            print(f"[WARN] FRED {series_id} attempt {attempt} failed: {e}")
            time.sleep(2)
    return {}


def fetch_bls_yoy_fallback(series_map):
    """Fallback to official US BLS Public API v1 (no key, 10-year chunks) for CPI & PPI."""
    cur_year = datetime.now().year
    windows = [
        (str(cur_year - 12), str(cur_year - 3)),
        (str(cur_year - 2), str(cur_year)),
    ]
    raw_monthly = {k: {} for k in series_map}
    rev_map = {v: k for k, v in series_map.items()}
    url = "https://api.bls.gov/publicAPI/v1/timeseries/data/"

    for start_y, end_y in windows:
        try:
            payload = {
                "seriesid": list(series_map.values()),
                "startyear": start_y,
                "endyear": end_y,
            }
            r = requests.post(
                url,
                json=payload,
                headers={"Content-Type": "application/json"},
                timeout=25,
            )
            r.raise_for_status()
            data = r.json()
            series_list = (data.get("Results") or {}).get("series") or []
            for s in series_list:
                key = rev_map.get(s.get("seriesID"))
                if not key:
                    continue
                for item in s.get("data") or []:
                    period = item.get("period", "")
                    if period.startswith("M") and period != "M13":
                        ym = f"{item['year']}-{period[1:]}"
                        try:
                            raw_monthly[key][ym] = float(item["value"])
                        except (ValueError, TypeError):
                            pass
        except Exception as e:
            print(f"[WARN] BLS fallback ({start_y}-{end_y}) failed: {e}")

    out = {k: compute_yoy(v) for k, v in raw_monthly.items()}
    for k, v in out.items():
        if v:
            print(f"[OK] BLS fallback {k}: {len(v)} months")
    return out


def fetch_eastmoney_macro(report_name, field_map, page_size=132):
    """Fetch China monthly macro indicators from EastMoney Datacenter."""
    try:
        url = (
            "https://datacenter-web.eastmoney.com/api/data/v1/get"
            f"?reportName={report_name}&columns=ALL&pageSize={page_size}"
            "&sortColumns=REPORT_DATE&sortTypes=-1"
        )
        r = requests.get(url, headers=HEADERS, timeout=15)
        r.raise_for_status()
        rows = (r.json().get("result") or {}).get("data") or []
        out = {}
        for row in rows:
            dt = row.get("REPORT_DATE")
            if not dt:
                continue
            ym = str(dt)[:7]
            item = {}
            for out_key, src_key in field_map.items():
                val = row.get(src_key)
                if val is not None and val != "":
                    try:
                        item[out_key] = round(float(val), 2)
                    except (ValueError, TypeError):
                        pass
            if item:
                out[ym] = item
        return out
    except Exception as e:
        print(f"[WARN] EastMoney {report_name} fetch failed: {e}")
        return {}


def build_macro_dataset(gold_monthly_map, prev_macro=None):
    prev_macro = prev_macro or {}

    # US Macro: try FRED first, fallback to BLS Public API for CPI & PPI if needed
    us_cpi = fetch_fred_yoy("CPIAUCSL")
    us_ppi = fetch_fred_yoy("PPIACO")
    us_m2 = fetch_fred_yoy("M2SL")

    if not us_cpi or not us_ppi:
        bls = fetch_bls_yoy_fallback({"cpi": "CUSR0000SA0", "ppi": "WPU00000000"})
        if not us_cpi:
            us_cpi = bls.get("cpi") or {}
        if not us_ppi:
            us_ppi = bls.get("ppi") or {}

    us_yms = sorted(set(us_cpi.keys()) | set(us_ppi.keys()) | set(us_m2.keys()))[-120:]
    if us_yms:
        us_series = [
            {
                "ym": ym,
                "cpi": us_cpi.get(ym),
                "ppi": us_ppi.get(ym),
                "m2": us_m2.get(ym),
                "gold": gold_monthly_map.get(ym),
            }
            for ym in us_yms
        ]
    else:
        us_series = prev_macro.get("us") or []

    # China Macro (10 years)
    cn_cpi = fetch_eastmoney_macro("RPT_ECONOMY_CPI", {"cpi": "NATIONAL_SAME"})
    cn_ppi = fetch_eastmoney_macro("RPT_ECONOMY_PPI", {"ppi": "BASE_SAME"})
    cn_money = fetch_eastmoney_macro(
        "RPT_ECONOMY_CURRENCY_SUPPLY",
        {"m2": "BASIC_CURRENCY_SAME", "m1": "CURRENCY_SAME"},
    )
    cn_yms = sorted(set(cn_cpi.keys()) | set(cn_ppi.keys()) | set(cn_money.keys()))[-120:]
    if cn_yms:
        cn_series = []
        for ym in cn_yms:
            m1 = (cn_money.get(ym) or {}).get("m1")
            m2 = (cn_money.get(ym) or {}).get("m2")
            spread = round(m1 - m2, 2) if (m1 is not None and m2 is not None) else None
            cn_series.append({
                "ym": ym,
                "cpi": (cn_cpi.get(ym) or {}).get("cpi"),
                "ppi": (cn_ppi.get(ym) or {}).get("ppi"),
                "m1": m1,
                "m2": m2,
                "m1_m2": spread,
                "gold": gold_monthly_map.get(ym),
            })
    else:
        cn_series = prev_macro.get("cn") or []

    return {"us": us_series, "cn": cn_series}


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

    daily_klines = fetch_sge_klines(klt=101, limit=250)
    if len(daily_klines) >= 20:
        closes = [k["close"] for k in daily_klines]
        ma120 = round(sum(closes[-120:]) / min(len(closes), 120), 2)
        ma200 = round(sum(closes[-200:]) / min(len(closes), 200), 2)
        rsi14 = calc_rsi(closes, 14)
        payload["technicals"] = {
            "ma120": ma120,
            "ma200": ma200,
            "rsi14": rsi14,
            "last_kline_date": daily_klines[-1]["date"],
            "sample_days": len(daily_klines),
        }
        payload["history_daily"] = daily_klines[-120:]
        updated = True
        print(f"[OK] Technicals: MA120={ma120}, MA200={ma200}, RSI14={rsi14}")

    monthly_klines = fetch_sge_klines(klt=103, limit=135)
    gold_monthly_map = {k["date"][:7]: k["close"] for k in monthly_klines}
    macro = build_macro_dataset(gold_monthly_map, prev_macro=payload.get("macro"))
    if macro["us"] or macro["cn"]:
        payload["macro"] = macro
        updated = True
        print(f"[OK] Macro updated: US={len(macro['us'])}m, CN={len(macro['cn'])}m, GoldMonthly={len(gold_monthly_map)}m")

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
