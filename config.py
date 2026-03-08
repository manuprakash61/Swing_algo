"""
Configuration for MT5 Algo Trader
All settings for account, pairs, risk, and strategy.
"""

# ─── MT5 Account ──────────────────────────────────────────────────────────────
MT5_LOGIN    = 0           # Your MT5 account number
MT5_PASSWORD = ""          # Your MT5 password
MT5_SERVER   = ""          # Broker server, e.g. "ICMarkets-Demo"
MT5_PATH     = ""          # Optional: path to terminal64.exe

# ─── Symbols to Trade ─────────────────────────────────────────────────────────
FOREX_PAIRS = [
    "EURUSD", "GBPUSD", "USDJPY", "AUDUSD", "USDCAD",
    "USDCHF", "NZDUSD", "EURGBP", "EURJPY", "GBPJPY",
]

COMMODITY_PAIRS = [
    "XAUUSD",   # Gold
    "XAGUSD",   # Silver
    "USOIL",    # WTI Crude Oil
    "UKOIL",    # Brent Crude Oil
    "XPTUSD",   # Platinum
]

ALL_SYMBOLS = FOREX_PAIRS + COMMODITY_PAIRS

# ─── Timeframes ───────────────────────────────────────────────────────────────
SIGNAL_TF   = "M15"   # Signal timeframe (entry confirmation)
TREND_TF    = "H1"    # Trend timeframe (direction filter)
RANGE_TF    = "H4"    # Range detection timeframe

# ─── Risk Management ──────────────────────────────────────────────────────────
RISK_PERCENT      = 1.0    # % of balance risked per trade
MAX_OPEN_TRADES   = 5      # Maximum simultaneous open positions
MAX_TRADES_SYMBOL = 1      # Max open positions per symbol
ACCOUNT_LEVERAGE  = 100    # Account leverage (set by broker, read from MT5)
USE_ACCOUNT_LEVERAGE = True  # If True, read leverage from MT5 account

# Stop loss / take profit (in ATR multiples)
SL_ATR_MULT   = 1.5   # Stop loss = 1.5 × ATR
TP_ATR_MULT   = 3.0   # Take profit = 3.0 × ATR  (RR = 2:1)
TRAIL_ATR_MULT = 1.0  # Trailing stop = 1.0 × ATR (0 = disabled)

# Minimum R:R to take a trade
MIN_RR = 1.5

# ─── Strategy Parameters ──────────────────────────────────────────────────────
# Trend filter
EMA_FAST   = 21
EMA_SLOW   = 50
ADX_PERIOD = 14
ADX_MIN    = 20       # Only trade if ADX > this (trending market)

# RSI
RSI_PERIOD    = 14
RSI_OVERBOUGHT = 65
RSI_OVERSOLD  = 35

# MACD
MACD_FAST   = 12
MACD_SLOW   = 26
MACD_SIGNAL = 9

# Stochastic
STOCH_K     = 5
STOCH_D     = 3
STOCH_SLOW  = 3
STOCH_OB    = 80
STOCH_OS    = 20

# Bollinger Bands (range detection)
BB_PERIOD = 20
BB_STD    = 2.0
BB_SQUEEZE_RATIO = 0.6   # BB width / ATR; below this = squeeze (ranging)

# ATR
ATR_PERIOD = 14

# Candle patterns
USE_CANDLE_CONFIRM = True   # Require candle-pattern confirmation

# ─── Execution ────────────────────────────────────────────────────────────────
MAGIC_NUMBER  = 202501      # Unique ID for this bot's orders
DEVIATION      = 10         # Max price deviation in points
MAX_RETRIES    = 3          # Order retry attempts

# ─── Scanner ──────────────────────────────────────────────────────────────────
SCAN_INTERVAL_SECONDS = 60   # How often to rescan all symbols (seconds)
LOG_LEVEL = "INFO"           # DEBUG | INFO | WARNING | ERROR
