# %% [markdown]
# NOTE: **Code cải tiến dùng API và websocket của binance (Tương thích Python 3.8+)**

# %%
import os
from dotenv import load_dotenv
import asyncio
import json
import time
from datetime import datetime, timedelta
import matplotlib.dates as mdates
import matplotlib.patches as mpatches
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import requests
import websockets


# %%


# Lệnh này sẽ tự động tìm và nạp các biến trong file .env vào hệ thống
load_dotenv("key.env") #nếu cần file cụ thể thì cứ thêm "" vào trong ngoặc là được 

# Bây giờ bạn lấy các thông tin bảo mật ra xài bằng os.getenv('TÊN_BIẾN')
BOT_TOKEN = os.getenv("Telegram_pivot_bot_id")
TELEGRAM_CHAT_ID = os.getenv("Channel")

# Thử in ra kiểm tra xem code đã đọc được chưa
print(f"đã hoàn thành việc import token")

# %%


# ==========================================
# 1. CẤU HÌNH HỆ THỐNG ĐA CẶP & ĐA KHUNG
# ==========================================
TELEGRAM_BOT_TOKEN = BOT_TOKEN
TELEGRAM_CHAT_ID = TELEGRAM_CHAT_ID

# Cấu hình danh sách các cặp coin, timeframe và độ rộng Pivot mong muốn
PIVOT_CONFIGS = [
    {
        "symbol": "btcusdt",
        "timeframe": "15m",
        "pvwindow": 4,
        "topic_id": "31",  # Điền ID Topic Telegram nếu dùng Supergroup, không thì để None
    },
    {"symbol": "paxgusdt", "timeframe": "5m", "pvwindow": 3, "topic_id": "31"},
    # {"symbol": "solusdt", "timeframe": "5m", "pvwindow": 2, "topic_id": "31"},
]

df_storage = {}  # Lưu trữ dữ liệu dạng: df_storage["btcusdt_15m"]
last_reported_pivot_time = (
    {}
)  # Lưu mốc thời gian Pivot gần nhất để tránh gửi trùng

# ==========================================
# 2. REST API BINANCE: NẠP DỮ LIỆU LỊCH SỬ
# ==========================================
def fetch_binance_klines(symbol, interval, limit=200):
    """Tải lịch sử nến từ Binance REST API"""
    url = f"https://api.binance.com/api/v3/klines?symbol={symbol.upper()}&interval={interval}&limit={limit}"
    res = requests.get(url).json()

    df = pd.DataFrame(
        res,
        columns=[
            "time",
            "Open",
            "High",
            "Low",
            "Close",
            "Volume",
            "ct",
            "qav",
            "nt",
            "tbv",
            "tqv",
            "ig",
        ],
    )

    # Tiền xử lý dữ liệu
    df["time"] = pd.to_datetime(df["time"], unit="ms")
    df["local_time"] = df["time"] + pd.Timedelta(hours=7)  # Chuyển GMT sang GMT+7

    for col in ["Open", "High", "Low", "Close", "Volume"]:
        df[col] = df[col].astype(float)

    return df[["time", "local_time", "Open", "High", "Low", "Close", "Volume"]]


# ==========================================
# 3. TÍNH TOÁN CHỈ BÁO & PIVOT FRACTAL
# ==========================================
def calculate_indicators_and_pivots(df, pvwindow=3, rsi_period=14, ema_period=14):
    """Tính RSI, EMA và gán nhãn Pivot cho từng cây nến"""
    df = df.copy()

    # Tính RSI
    delta = df["Close"].diff()
    gains = delta.where(delta > 0, 0)
    losses = -delta.where(delta < 0, 0)
    avg_gain = gains.rolling(window=rsi_period, min_periods=rsi_period).mean()
    avg_loss = losses.rolling(window=rsi_period, min_periods=rsi_period).mean()
    rs = avg_gain / (avg_loss + 1e-9)
    df["RSI"] = 100 - (100 / (1 + rs))

    # Tính EMA
    df["EMA"] = df["Close"].ewm(span=ema_period, adjust=False).mean()

    # Tính Pivot Fractal
    pivot_values = [0] * len(df)
    highs = df["High"].values
    lows = df["Low"].values

    for candle in range(pvwindow, len(df) - pvwindow):
        pivotHigh = 1
        pivotLow = 2

        for i in range(candle - pvwindow, candle + pvwindow + 1):
            if i == candle:
                continue
            if lows[candle] > lows[i]:
                pivotLow = 0
            if highs[candle] < highs[i]:
                pivotHigh = 0

        if pivotHigh and pivotLow:
            pivot_values[candle] = 3
        elif pivotHigh:
            pivot_values[candle] = pivotHigh
        elif pivotLow:
            pivot_values[candle] = pivotLow

    df["isPivot"] = pivot_values
    return df


# ==========================================
# 4. MODULE VẼ CHART CANDLESTICK PIVOT
# ==========================================
def plot_pivot_chart(
    df, symbol, timeframe, save_path="temp_pivot_chart.png"
):
    """Vẽ biểu đồ nến kèm mũi tên Đỉnh/Đáy Pivot"""
    try:
        df_chart = df.tail(160).copy().reset_index(drop=True)
        df_chart["date_num"] = mdates.date2num(df_chart["local_time"])

        fig, ax = plt.subplots(figsize=(12, 6))
        width = 0.003 * (
            df_chart["date_num"].max() - df_chart["date_num"].min()
        )

        # Vẽ Nến Nhật
        for i in range(len(df_chart)):
            color = (
                "green"
                if df_chart.iloc[i]["Close"] >= df_chart.iloc[i]["Open"]
                else "red"
            )
            ax.add_patch(
                mpatches.Rectangle(
                    (
                        df_chart.iloc[i]["date_num"] - width / 2,
                        min(
                            df_chart.iloc[i]["Open"], df_chart.iloc[i]["Close"]
                        ),
                    ),
                    width,
                    abs(
                        df_chart.iloc[i]["Close"] - df_chart.iloc[i]["Open"]
                    ),
                    color=color,
                )
            )
            ax.vlines(
                df_chart.iloc[i]["date_num"],
                df_chart.iloc[i]["Low"],
                df_chart.iloc[i]["High"],
                color=color,
                linewidth=1,
            )

        # Vẽ Mũi Tên Pivot High / Low
        pivot_highs = df_chart[df_chart["isPivot"].isin([1, 3])]
        pivot_lows = df_chart[df_chart["isPivot"].isin([2, 3])]

        for idx, row in pivot_highs.iterrows():
            ax.annotate(
                "",
                xy=(row["date_num"], row["High"] * 1.001),
                xytext=(row["date_num"], row["High"] * 1.005),
                arrowprops=dict(
                    facecolor="green", shrink=0.05, headwidth=7, headlength=6
                ),
            )

        for idx, row in pivot_lows.iterrows():
            ax.annotate(
                "",
                xy=(row["date_num"], row["Low"] * 0.999),
                xytext=(row["date_num"], row["Low"] * 0.995),
                arrowprops=dict(
                    facecolor="red", shrink=0.05, headwidth=7, headlength=8
                ),
            )

        ax.xaxis_date()
        ax.xaxis.set_major_formatter(mdates.DateFormatter("%d/%m %H:%M"))
        plt.xticks(rotation=30)
        ax.set_title(f"{symbol.upper()} ({timeframe}) - Pivot Chart")
        ax.grid(True, linestyle="--", alpha=0.3)
        plt.tight_layout()

        plt.savefig(save_path)
        plt.close()
        return save_path
    except Exception as e:
        print(f"⚠️ Error generating plot: {e}")
        return None


# ==========================================
# 5. TELEGRAM ALERT MODULE
# ==========================================
def send_telegram_pivot(
    symbol, timeframe, pivot_type, pivot_row, image_path, topic_id=None
):
    """Gửi tin nhắn cảnh báo Pivot mới kèm hình ảnh lên Telegram"""
    time_str = pivot_row["local_time"].strftime("%H:%M:%S %d/%m/%Y")

    message = (
        f"🔔 **NEW PIVOT DETECTED!**\n\n"
        f"🔀 **Pair:** #{symbol.upper()} | **TF:** `{timeframe}`\n"
        f"📊 **Type:** **{pivot_type}**\n"
        f"──────────────────────\n"
        f"📈 **High:** `{pivot_row['High']}` $\n"
        f"📉 **Low:** `{pivot_row['Low']}` $\n"
        f"💵 **Close:** `{pivot_row['Close']}` $\n"
        f"──────────────────────\n"
        f"⏰ **Time (GMT+7):** `{time_str}`"
    )

    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendPhoto"
    payload = {
        "chat_id": TELEGRAM_CHAT_ID,
        "caption": message,
        "parse_mode": "Markdown",
    }
    if topic_id:
        payload["message_thread_id"] = topic_id

    try:
        if image_path and os.path.exists(image_path):
            with open(image_path, "rb") as photo:
                requests.post(url, data=payload, files={"photo": photo})
        print(f"[{time.strftime('%H:%M:%S')}] 🚀 Sent Telegram Pivot Alert: {symbol.upper()} ({timeframe})")
    except Exception as e:
        print(f"⚠️ Error sending Telegram alert: {e}")


# ==========================================
# 6. KIỂM TRA PIVOT MỚI KHI NẾN ĐÓNG
# ==========================================
def process_pivot_check(symbol, timeframe, pvwindow, topic_id):
    """Xử lý kiểm tra Pivot mới sau khi cây nến vừa đóng"""
    global last_reported_pivot_time
    storage_key = f"{symbol.lower()}_{timeframe}"

    if storage_key not in df_storage:
        return

    # 1. Tính toán lại Pivot cho dữ liệu hiện tại
    df_raw = df_storage[storage_key]
    df_calc = calculate_indicators_and_pivots(df_raw, pvwindow=pvwindow)
    df_storage[storage_key] = df_calc

    # 2. Với pvwindow, cây nến chốt Pivot chính xác nằm ở vị trí (-1 - pvwindow)
    check_idx = -1 - pvwindow
    if abs(check_idx) > len(df_calc):
        return

    target_candle = df_calc.iloc[check_idx]
    pivot_val = target_candle["isPivot"]
    candle_time = target_candle["local_time"]

    # 3. Nếu nến đó là Pivot VÀ chưa được thông báo trước đó
    if pivot_val != 0:
        if (
            last_reported_pivot_time.get(storage_key) != candle_time
        ):  # Tránh trùng
            pivot_type = "UNKNOWN"
            if pivot_val == 1:
                pivot_type = "🔴 PIVOT HIGH (ĐỈNH)"
            elif pivot_val == 2:
                pivot_type = "🟢 PIVOT LOW (ĐÁY)"
            elif pivot_val == 3:
                pivot_type = "🟡 PIVOT HIGH & LOW"

            # Vẽ Chart
            chart_file = plot_pivot_chart(df_calc, symbol, timeframe)

            # Gửi Telegram
            send_telegram_pivot(
                symbol,
                timeframe,
                pivot_type,
                target_candle,
                chart_file,
                topic_id,
            )

            # Đánh dấu thời gian đã thông báo
            last_reported_pivot_time[storage_key] = candle_time

            # Xóa file ảnh tạm
            if chart_file and os.path.exists(chart_file):
                os.remove(chart_file)


# ==========================================
# 7. WEBSOCKET ENGINE ĐA CẶP/TF BINANCE
# ==========================================
async def binance_pivot_websocket():
    active_streams = []
    for cfg in PIVOT_CONFIGS:
        s = cfg["symbol"].lower()
        tf = cfg["timeframe"]
        active_streams.append(f"{s}@kline_{tf}")

    ws_url = (
        f"wss://stream.binance.com:9443/stream?streams={'/'.join(active_streams)}"
    )

    # Lấy event loop hiện tại (Dành cho Python 3.8)
    loop = asyncio.get_event_loop()

    while True:
        try:
            async with websockets.connect(
                ws_url, ping_interval=60, ping_timeout=60
            ) as ws:
                print(
                    f"🔌 Binance WebSocket Connected! Streams active: {len(active_streams)}"
                )
                print("⏳ Loading historical base candles from Binance REST API...")

                # Nạp dữ liệu lịch sử cho từng cặp/TF
                for cfg in PIVOT_CONFIGS:
                    s = cfg["symbol"].lower()
                    tf = cfg["timeframe"]
                    storage_key = f"{s}_{tf}"
                    df_storage[storage_key] = fetch_binance_klines(s, tf)

                print("✅ Historical base candles loaded. Bot listening to live streams!")

                while True:
                    msg = await ws.recv()
                    data = json.loads(msg)

                    stream_name = data["stream"]  # Dạng: btcusdt@kline_15m
                    symbol = stream_name.split("@")[0]
                    tf = stream_name.split("_")[1]

                    kline = data["data"]["k"]
                    is_closed = kline["x"]  # Nến vừa đóng

                    if is_closed:
                        storage_key = f"{symbol}_{tf}"
                        new_row = {
                            "time": pd.to_datetime(kline["t"], unit="ms"),
                            "local_time": pd.to_datetime(
                                kline["t"], unit="ms"
                            )
                            + pd.Timedelta(hours=7),
                            "Open": float(kline["o"]),
                            "High": float(kline["h"]),
                            "Low": float(kline["l"]),
                            "Close": float(kline["c"]),
                            "Volume": float(kline["v"]),
                        }

                        # Append nến mới & loại bỏ nến cũ nhất
                        df = df_storage[storage_key]
                        df = pd.concat(
                            [df, pd.DataFrame([new_row])], ignore_index=True
                        )
                        df_storage[storage_key] = df.iloc[1:]

                        print(
                            f"[{time.strftime('%H:%M:%S')}] 🕯️ Candle CLOSED: {symbol.upper()} ({tf})"
                        )

                        # Tìm cấu hình tương ứng để chạy kiểm tra Pivot
                        for cfg in PIVOT_CONFIGS:
                            if (
                                cfg["symbol"].lower() == symbol
                                and cfg["timeframe"] == tf
                            ):
                                # 👉 SỬA ĐỔI DÀNH CHO PYTHON 3.8:
                                # Dùng loop.run_in_executor thay thế cho asyncio.to_thread
                                loop.run_in_executor(
                                    None,
                                    process_pivot_check,
                                    symbol,
                                    tf,
                                    cfg["pvwindow"],
                                    cfg["topic_id"],
                                )

        except Exception as e:
            print(f"⚠️ WebSocket Connection Lost ({e}). Reconnecting in 5s...")
            await asyncio.sleep(5)


# ==========================================
# 8. HÀM RUN MAIN AN TOÀN
# ==========================================
def run_pivot_bot():
    """Hàm khởi chạy Bot an toàn cho Jupyter / Terminal trên Python 3.8"""
    print("🚀 Initializing Binance Pivot Multi-Stream Bot...")
    try:
        loop = asyncio.get_event_loop()
        if loop.is_running():
            asyncio.create_task(binance_pivot_websocket())
        else:
            loop.run_until_complete(binance_pivot_websocket())
    except Exception as e:
        asyncio.run(binance_pivot_websocket())


if __name__ == "__main__":
    run_pivot_bot()
