from __future__ import annotations

import httpx

from core.assets.base import BaseProvider
from core.assets.providers.crypto import CryptoProvider
from core.assets.providers.currency import CurrencyPairProvider
from core.assets.providers.steam import SteamProvider
from core.assets.providers.stocks import StockProvider
from core.assets.providers.wb import WildberriesProvider
from core.enums import AssetKind


class ProviderRegistry:
    """Единая точка получения провайдера по типу актива.

    Чтобы добавить новый источник: реализовать BaseProvider, добавить значение
    AssetKind и зарегистрировать его здесь. Остальной код не меняется.
    """

    def __init__(self, http: httpx.AsyncClient) -> None:
        self._providers: dict[AssetKind, BaseProvider] = {
            AssetKind.CURRENCY: CurrencyPairProvider(http),
            AssetKind.CRYPTO: CryptoProvider(http),
            AssetKind.STOCK: StockProvider(http),
            AssetKind.STEAM: SteamProvider(http),
            AssetKind.WB: WildberriesProvider(http),
        }

    def get(self, kind: AssetKind | str) -> BaseProvider:
        return self._providers[AssetKind(kind)]

    def all(self) -> dict[AssetKind, BaseProvider]:
        return dict(self._providers)
