from enum import Enum


class AssetKind(str, Enum):
    CURRENCY = "currency"
    CRYPTO = "crypto"
    STOCK = "stock"
    STEAM = "steam"
    WB = "wb"

    @property
    def label_key(self) -> str:
        return f"kind.{self.value}"


# Используется авто-определением пары: BTC/USDT -> крипта, EUR/USD -> валюта.
# Список не обязан быть полным: если пары нет здесь, её разберёт валютный провайдер
# и вернёт ошибку при запросе цены.
CRYPTO_CODES: frozenset[str] = frozenset(
    {
        "BTC",
        "ETH",
        "USDT",
        "USDC",
        "BNB",
        "SOL",
        "XRP",
        "ADA",
        "DOGE",
        "TON",
        "TRX",
        "AVAX",
        "DOT",
        "LINK",
        "MATIC",
        "LTC",
        "BCH",
        "SHIB",
        "UNI",
        "ATOM",
        "ETC",
        "XLM",
        "NEAR",
        "APT",
        "ARB",
        "OP",
        "FIL",
        "INJ",
        "SUI",
        "PEPE",
    }
)
