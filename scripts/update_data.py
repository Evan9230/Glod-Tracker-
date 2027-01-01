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

# FIRE 自选股 & 推荐吃息 ETF 列表（含用户自选 + 精选高股息 ETF）
FIRE_WATCHLIST_CONFIG = [
    # 核心 & 推荐高股息 ETF
    {"secid": "1.515100", "code": "515100", "name": "红利低波100ETF", "group": "核心/推荐ETF", "tag": "已持仓·底座", "ref_yield": 4.9},
    {"secid": "1.515450", "code": "515450", "name": "红利低波50ETF", "group": "核心/推荐ETF", "tag": "自选·均衡", "ref_yield": 4.8},
    {"secid": "1.512890", "code": "512890", "name": "红利低波ETF", "group": "核心/推荐ETF", "tag": "推荐·季分红", "ref_yield": 5.0},
    {"secid": "1.513920", "code": "513920", "name": "港股通央企红利ETF", "group": "核心/推荐ETF", "tag": "推荐·港股高息", "ref_yield": 6.2},
    {"secid": "0.159207", "code": "159207", "name": "高股息ETF广发", "group": "核心/推荐ETF", "tag": "推荐·低费率0.2%", "ref_yield": 5.5},
    {"secid": "116.03441", "code": "03441.HK", "name": "南方东西精选", "group": "核心/推荐ETF", "tag": "自选·港股+美股", "ref_yield": 4.5},
    # 永续水电
    {"secid": "1.600900", "code": "600900", "name": "长江电力", "group": "永续水电", "tag": "自选·水电龙头", "ref_yield": 3.2},
    {"secid": "1.600025", "code": "600025", "name": "华能水电", "group": "永续水电", "tag": "自选·水电", "ref_yield": 2.4},
    {"secid": "1.600674", "code": "600674", "name": "川投能源", "group": "永续水电", "tag": "自选·水电", "ref_yield": 2.6},
    # 高息金融
    {"secid": "1.600036", "code": "600036", "name": "招商银行", "group": "高息金融", "tag": "自选·股份行", "ref_yield": 4.5},
    {"secid": "1.601398", "code": "601398", "name": "工商银行", "group": "高息金融", "tag": "自选·四大行", "ref_yield": 4.6},
    {"secid": "1.601939", "code": "601939", "name": "建设银行", "group": "高息金融", "tag": "自选·四大行", "ref_yield": 4.5},
    {"secid": "1.601288", "code": "601288", "name": "农业银行", "group": "高息金融", "tag": "自选·四大行", "ref_yield": 4.4},
    {"secid": "1.601988", "code": "601988", "name": "中国银行", "group": "高息金融", "tag": "自选·四大行", "ref_yield": 4.5},
    {"secid": "1.601318", "code": "601318", "name": "中国平安", "group": "高息金融", "tag": "自选·保险", "ref_yield": 4.5},
    {"secid": "1.600901", "code": "600901", "name": "江苏金租", "group": "高息金融", "tag": "自选·金租", "ref_yield": 5.2},
    # 周期/观察
    {"secid": "1.601006", "code": "601006", "name": "大秦铁路", "group": "周期/观察", "tag": "自选·煤运周期", "ref_yield": 5.8},
    {"secid": "1.601899", "code": "601899", "name": "紫金矿业", "group": "周期/观察", "tag": "自选·强周期金铜", "ref_yield": 1.8},
]

# 用户其他场内持仓行情（用于自动计算持仓盈亏）
EXTRA_HOLDING_QUOTES = [
    {"secid": "0.160644", "code": "160644", "name": "港美互联网LOF"},
    {"secid": "1.515880", "code": "515880", "name": "通信ETF国泰"},
    {"secid": "1.513130", "code": "513130", "name": "恒生科技ETF"},
]

# 用户场外 QDII 基金净值
OTC_HOLDING_FUNDS = [
    {"code": "100055", "name": "富国全球科技互联网(QDII)A"},
    {"code": "160213", "name": "国泰纳指"},
    {"code": "016664", "name": "天弘全球高端制造(QDII)A"},
    {"code": "017730", "name": "嘉实全球产业升级(QDII)A"},
]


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


def fetch_security_snapshot(secid, code, name, include_history=False):
    """Fetch spot price, daily change, PE/PB and 250-day forward-adjusted technicals."""
    price = None
    change_pct = None
    pe_ttm = None
    pb = None
    try:
        url = (
            f"https://push2.eastmoney.com/api/qt/stock/get?secid={secid}"
            "&fields=f43,f60,f58,f59,f170,f162,f167"
        )
        r = requests.get(url, headers=HEADERS, timeout=10)
        r.raise_for_status()
        data = r.json().get("data") or {}
        decimals = int(data.get("f59") or 2)
        raw = data.get("f43")
        if raw in (None, "-"):
            raw = data.get("f60")
        if raw not in (None, "-"):
            val = float(raw) / (10 ** decimals)
            if val > 0:
                price = round(val, decimals)
        if data.get("f170") not in (None, "-"):
            change_pct = round(float(data["f170"]) / 100.0, 2)
        if data.get("f162") not in (None, "-"):
            v = float(data["f162"]) / 100.0
            if 0 < v < 500:
                pe_ttm = round(v, 1)
        if data.get("f167") not in (None, "-"):
            v = float(data["f167"]) / 100.0
            if 0 < v < 50:
                pb = round(v, 2)
    except Exception as e:
        print(f"[WARN] Spot {code} failed: {e}")

    daily = []
    try:
        url = (
            "https://push2his.eastmoney.com/api/qt/stock/kline/get"
            f"?secid={secid}&fields1=f1,f2,f3,f4,f5,f6&fields2=f51,f52,f53,f54,f55,f56"
            "&klt=101&fqt=1&end=20500101&lmt=250"
        )
        r = requests.get(url, headers=HEADERS, timeout=12)
        r.raise_for_status()
        klines = (r.json().get("data") or {}).get("klines") or []
        for row in klines:
            parts = row.split(",")
            if len(parts) >= 4:
                close = float(parts[2])
                high = float(parts[3])
                if close > 0:
                    daily.append({"date": parts[0], "close": round(close, 3), "high": round(high, 3)})
    except Exception as e:
        print(f"[WARN] Klines {code} failed: {e}")

    if not daily and price is None:
        return None

    closes = [d["close"] for d in daily]
    if price is None and closes:
        price = closes[-1]

    ma120 = round(sum(closes[-120:]) / min(len(closes), 120), 3) if closes else None
    ma200 = round(sum(closes[-200:]) / min(len(closes), 200), 3) if closes else None
    rsi14 = calc_rsi(closes, 14) if len(closes) >= 15 else None
    bias120 = round((price - ma120) / ma120 * 100.0, 2) if (price and ma120) else None
    recent_highs = [d["high"] for d in daily[-120:]] if daily else []
    high_120 = max(recent_highs) if recent_highs else price
    drawdown_120 = round((price - high_120) / high_120 * 100.0, 2) if (price and high_120) else 0.0

    item = {
        "code": code,
        "name": name,
        "price": price,
        "change_pct": change_pct,
        "pe_ttm": pe_ttm,
        "pb": pb,
        "ma120": ma120,
        "ma200": ma200,
        "bias120_pct": bias120,
        "rsi14": rsi14,
        "high_120": round(high_120, 3) if high_120 else None,
        "drawdown_120_pct": drawdown_120,
        "last_date": daily[-1]["date"] if daily else None,
    }
    if include_history:
        item["history_daily"] = [{"date": d["date"], "close": d["close"]} for d in daily[-120:]]
    return item


def fetch_otc_fund_nav(code):
    """Fetch latest official NAV for an OTC/QDII fund from EastMoney."""
    try:
        url = f"https://api.fund.eastmoney.com/f10/lsjz?fundCode={code}&pageIndex=1&pageSize=1"
        headers = dict(HEADERS)
        headers["Referer"] = f"https://fundf10.eastmoney.com/jjjz_{code}.html"
        r = requests.get(url, headers=headers, timeout=12)
        r.raise_for_status()
        rows = ((r.json().get("Data") or {}).get("LSJZList")) or []
        if rows:
            nav = float(rows[0]["DWJZ"])
            dt = rows[0].get("FSRQ")
            chg = rows[0].get("JZZZL")
            chg_f = round(float(chg), 2) if chg not in (None, "") else None
            print(f"[OK] OTC Fund {code}: NAV={nav} ({dt})")
            return {"code": code, "nav": round(nav, 4), "date": dt, "change_pct": chg_f}
    except Exception as e:
        print(f"[WARN] OTC Fund {code} fetch failed: {e}")
    return None


def compute_yoy(monthly):
    yoy = {}
    for ym, val in sorted(monthly.items()):
        y, m = int(ym[:4]), int(ym[5:7])
        prev_ym = f"{y - 1:04d}-{m:02d}"
        if prev_ym in monthly and monthly[prev_ym] != 0:
            yoy[ym] = round((val / monthly[prev_ym] - 1.0) * 100.0, 2)
    return yoy


def fetch_fred_yoy(series_id):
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
            r = requests.post(url, json=payload, headers={"Content-Type": "application/json"}, timeout=25)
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


def build_fire_dataset(prev_fire=None):
    prev_fire = prev_fire or {}
    watchlist = []
    etf_515100 = prev_fire.get("etf_515100")
    quotes = dict(prev_fire.get("quotes") or {})

    for cfg in FIRE_WATCHLIST_CONFIG:
        is_main = cfg["code"] == "515100"
        snap = fetch_security_snapshot(cfg["secid"], cfg["code"], cfg["name"], include_history=is_main)
        if snap:
            snap["group"] = cfg["group"]
            snap["tag"] = cfg["tag"]
            snap["ref_yield"] = cfg["ref_yield"]
            if is_main:
                etf_515100 = dict(snap)
            slim = {k: v for k, v in snap.items() if k != "history_daily"}
            watchlist.append(slim)
            quotes[cfg["code"]] = {
                "price": snap["price"],
                "change_pct": snap["change_pct"],
                "date": snap["last_date"],
            }
            print(f"[OK] Watchlist {cfg['code']} {cfg['name']}: {snap['price']} (bias120={snap['bias120_pct']}%)")

    for h in EXTRA_HOLDING_QUOTES:
        snap = fetch_security_snapshot(h["secid"], h["code"], h["name"], include_history=False)
        if snap and snap["price"] is not None:
            quotes[h["code"]] = {
                "price": snap["price"],
                "change_pct": snap["change_pct"],
                "date": snap["last_date"],
            }
            print(f"[OK] Holding quote {h['code']}: {snap['price']}")

    for f_cfg in OTC_HOLDING_FUNDS:
        nav_info = fetch_otc_fund_nav(f_cfg["code"])
        if nav_info:
            quotes[f_cfg["code"]] = {
                "price": nav_info["nav"],
                "change_pct": nav_info["change_pct"],
                "date": nav_info["date"],
            }

    return {
        "etf_515100": etf_515100,
        "watchlist": watchlist or prev_fire.get("watchlist") or [],
        "quotes": quotes,
    }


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
        print(f"[OK] Macro updated: US={len(macro['us'])}m, CN={len(macro['cn'])}m")

    fire_data = build_fire_dataset(prev_fire=payload.get("fire"))
    if fire_data.get("etf_515100") or fire_data.get("watchlist"):
        payload["fire"] = fire_data
        updated = True
        print(f"[OK] FIRE updated: watchlist={len(fire_data['watchlist'])}, quotes={len(fire_data['quotes'])}")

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
