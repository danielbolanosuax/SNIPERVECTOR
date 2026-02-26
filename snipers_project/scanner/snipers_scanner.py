# ============================================================
# MODELO SNIPERS v4.0 — S&P 500 SCANNER
# Data Source: Massive.com REST API (Polygon-compatible)
# ============================================================

import requests
import pandas as pd
import pandas_ta as ta
import time
import os
import json
from datetime import datetime, date, timedelta
from dotenv import load_dotenv
from tqdm import tqdm

load_dotenv()

# ============================================================
# CONFIGURACIÓN
# ============================================================
MASSIVE_API_KEY   = os.getenv("MASSIVE_API_KEY")
BASE_URL          = "https://api.massive.com"
THRESHOLD_SCORE   = 85
CACHE_DIR         = "data/cache_ohlcv"
RESULTS_FILE      = "data/sniper_results.csv"
SCAN_LOG_FILE     = "data/scan_log.json"

os.makedirs(CACHE_DIR, exist_ok=True)
os.makedirs("data", exist_ok=True)

# Pesos del scoring
W_EMA=15; W_LIQ=15; W_RSI=30; W_STOCH=10; W_KONCORDE=40; W_BVB=10; W_DIV=5

# ============================================================
# 1. LISTA S&P 500
# ============================================================
def get_sp500_tickers() -> list:
    try:
        df = pd.read_html("https://en.wikipedia.org/wiki/List_of_S%26P_500_companies")[0]
        tickers = df["Symbol"].str.replace(".", "-", regex=False).tolist()
        print(f"✅ {len(tickers)} tickers cargados del S&P 500")
        return tickers
    except Exception as e:
        print(f"❌ Error cargando tickers: {e}")
        return []

# ============================================================
# 2. DESCARGA OHLCV CON MASSIVE REST API
#    Endpoint compatible con Polygon.io v2
# ============================================================
def fetch_ohlcv(symbol: str) -> pd.DataFrame | None:
    cache_path = os.path.join(CACHE_DIR, f"{symbol}_{date.today()}.csv")

    # Usar caché si ya se descargó hoy
    if os.path.exists(cache_path):
        df = pd.read_csv(cache_path, index_col=0, parse_dates=True)
        return df if len(df) >= 200 else None

    date_from = (datetime.now() - timedelta(days=400)).strftime("%Y-%m-%d")
    date_to   = (datetime.now() - timedelta(days=1)).strftime("%Y-%m-%d")

    url = (
        f"{BASE_URL}/v2/aggs/ticker/{symbol}/range/1/day"
        f"/{date_from}/{date_to}"
        f"?adjusted=true&sort=asc&limit=300&apiKey={MASSIVE_API_KEY}"
    )

    try:
        r = requests.get(url, timeout=15)
        data = r.json()

        if data.get("status") not in ["OK", "DELAYED"] or not data.get("results"):
            return None

        df = pd.DataFrame(data["results"])
        df["timestamp"] = pd.to_datetime(df["t"], unit="ms")
        df = df.set_index("timestamp")
        df = df.rename(columns={
            "o": "open", "h": "high",
            "l": "low",  "c": "close",
            "v": "volume"
        })[["open", "high", "low", "close", "volume"]]

        if len(df) < 200:
            return None

        df.to_csv(cache_path)
        return df

    except Exception as e:
        return None

# ============================================================
# 3. MOTOR DE SCORING (réplica exacta del Pine Script)
# ============================================================
def calculate_score(df: pd.DataFrame) -> dict | None:
    if len(df) < 200:
        return None

    close  = df["close"]
    high   = df["high"]
    low    = df["low"]
    volume = df["volume"]
    ohlc4  = (df["open"] + high + low + close) / 4

    ema45  = ta.ema(close, length=45)
    ema50  = ta.ema(close, length=50)
    ema150 = ta.ema(close, length=150)
    ema200 = ta.ema(close, length=200)

    c = close.iloc[-1]
    trend_bullish = (c > ema150.iloc[-1]) and (c > ema200.iloc[-1])
    pullback_zone = (low.iloc[-1] <= ema50.iloc[-1]) or (c <= ema50.iloc[-1] * 1.005)

    rsi       = ta.rsi(close, length=14)
    rsi_val   = rsi.iloc[-1]
    rsi_cond  = rsi_val < 32
    div_bull  = (c < close.iloc[-6]) and (rsi_val > rsi.iloc[-6])

    stoch     = ta.stoch(high, low, close, k=14, d=1, smooth_k=1)
    stoch_k   = stoch.iloc[:, 0].iloc[-1]
    stoch_cond = stoch_k < 20

    ma_bvb   = ta.ema(close, length=14)
    bvb_bull = (high.iloc[-1] - ma_bvb.iloc[-1]) > (ma_bvb.iloc[-1] - low.iloc[-1])

    # Koncorde
    vol_up = volume > volume.shift(1)
    vol_dn = volume < volume.shift(1)

    def calc_vi(mask):
        vi = [0.0]
        for i in range(1, len(close)):
            chg = ((close.iloc[i] - close.iloc[i-1]) / close.iloc[i-1]) * volume.iloc[i]
            vi.append(vi[-1] + chg if mask.iloc[i] else vi[-1])
        return pd.Series(vi, index=close.index)

    pvi_s  = calc_vi(vol_up)
    pvim   = ta.ema(pvi_s, length=15)
    oscp   = (pvi_s - pvim) * 100 / (pvim.rolling(90).max() - pvim.rolling(90).min()).replace(0, 1e-9)

    nvi_s  = calc_vi(vol_dn)
    nvim   = ta.ema(nvi_s, length=15)
    azul_k = (nvi_s - nvim) * 100 / (nvim.rolling(90).max() - nvim.rolling(90).min()).replace(0, 1e-9)

    rsi_o  = ta.rsi(ohlc4, length=14)
    basis  = ta.sma(ohlc4, length=25)
    std_   = ohlc4.rolling(25).std()
    boll   = ((ohlc4 - basis) / (2 * std_).replace(0, 1e-9)) * 100
    low21  = low.rolling(21).min()
    high21 = high.rolling(21).max()
    straw  = ta.sma(100 * (ohlc4 - low21) / (high21 - low21).replace(0, 1e-9), length=3) / 3
    marron = (rsi_o + rsi_o + boll + straw) / 2
    verde_k = marron + oscp
    koncorde_cond = azul_k.iloc[-1] > verde_k.iloc[-1]

    # Score
    score = 0
    if trend_bullish:  score += W_EMA
    if pullback_zone:  score += W_LIQ
    if rsi_cond:       score += W_RSI
    if div_bull:       score += W_DIV
    if stoch_cond:     score += W_STOCH
    if koncorde_cond:  score += W_KONCORDE
    if bvb_bull:       score += W_BVB

    return {
        "score":         score,
        "close":         round(c, 2),
        "rsi":           round(rsi_val, 2),
        "stoch_k":       round(stoch_k, 2),
        "trend_bullish": trend_bullish,
        "pullback_zone": pullback_zone,
        "rsi_cond":      rsi_cond,
        "stoch_cond":    stoch_cond,
        "koncorde":      koncorde_cond,
        "bvb_bull":      bvb_bull,
        "divergence":    div_bull,
        "ema50":         round(ema50.iloc[-1], 2),
        "ema150":        round(ema150.iloc[-1], 2),
        "ema200":        round(ema200.iloc[-1], 2),
    }

# ============================================================
# 4. SCANNER PRINCIPAL
# ============================================================
def run_scanner():
    print(f"\n{'='*60}")
    print(f"  MODELO SNIPERS v4.0 — S&P 500 FULL SCAN")
    print(f"  Fuente: Massive.com REST API")
    print(f"  {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print(f"{'='*60}\n")

    tickers = get_sp500_tickers()
    results = []
    errors  = []
    start_t = datetime.now()

    for ticker in tqdm(tickers, desc="Escaneando"):
        df = fetch_ohlcv(ticker)
        if df is not None:
            result = calculate_score(df)
            if result:
                result["ticker"]    = ticker
                result["date"]      = str(date.today())
                result["timestamp"] = datetime.now().isoformat()
                results.append(result)
        else:
            errors.append(ticker)
        time.sleep(0.12)  # ~8 requests/seg, bien por debajo del límite

    # Guardar CSV y JSON
    df_out = pd.DataFrame(results)
    df_out.to_csv(RESULTS_FILE, index=False)
    df_out.to_json("data/sniper_results.json", orient="records", indent=2)

    # Log
    duration = round((datetime.now() - start_t).total_seconds(), 2)
    log = {"runs": []}
    if os.path.exists(SCAN_LOG_FILE):
        with open(SCAN_LOG_FILE) as f:
            log = json.load(f)

    log["runs"].append({
        "timestamp":     datetime.now().isoformat(),
        "duration_sec":  duration,
        "tickers_ok":    len(results),
        "tickers_error": len(errors),
        "signals_found": int((df_out["score"] >= THRESHOLD_SCORE).sum()),
        "errors":        errors[:20]
    })
    log["runs"]        = log["runs"][-50:]
    log["last_run"]    = datetime.now().isoformat()
    log["last_status"] = "success"

    with open(SCAN_LOG_FILE, "w") as f:
        json.dump(log, f, indent=2)

    # Mostrar resultados
    signals = df_out[df_out["score"] >= THRESHOLD_SCORE].sort_values("score", ascending=False)
    print(f"\n✅ Completado en {duration}s | OK: {len(results)} | Errores: {len(errors)}")
    print(f"🚀 Señales activas (score >= {THRESHOLD_SCORE}): {len(signals)}\n")

    if not signals.empty:
        print(signals[["ticker","score","close","rsi","stoch_k","koncorde","date"]].to_string(index=False))

    print(f"\n📁 CSV  → data/sniper_results.csv")
    print(f"📁 JSON → data/sniper_results.json")
    return df_out

if __name__ == "__main__":
    run_scanner()
