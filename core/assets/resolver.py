from __future__ import annotations

import re

from core.assets.base import AssetRef, UnsupportedInput
from core.assets.registry import ProviderRegistry
from core.enums import CRYPTO_CODES, AssetKind

PAIR_RE = re.compile(
    r"^(?P<base>[A-Za-z]{3,15})\s*[/\-]\s*(?P<quote>[A-Za-z]{2,10})$"
)
WB_DIGITS_RE = re.compile(r"^\d{5,12}$")


class Resolver:
    """Автоопределение типа актива по ссылке или валютной паре."""

    def __init__(self, registry: ProviderRegistry) -> None:
        self.registry = registry

    async def resolve_auto(self, text: str) -> AssetRef | None:
        value = text.strip()

        if re.search(r"https?://", value, re.IGNORECASE):
            for kind in (AssetKind.WB, AssetKind.STEAM):
                ref = await self.registry.get(kind).resolve(value)
                if ref is not None:
                    return ref
            raise UnsupportedInput("Поддерживаются ссылки Wildberries и Steam")

        match = PAIR_RE.fullmatch(value)
        if match:
            base = match.group("base").upper()
            quote = match.group("quote").upper()
            if base in CRYPTO_CODES or quote in CRYPTO_CODES:
                ref = await self.registry.get(AssetKind.CRYPTO).resolve(value)
                if ref is not None:
                    return ref
            ref = await self.registry.get(AssetKind.CURRENCY).resolve(value)
            if ref is not None:
                return ref
            return None

        if WB_DIGITS_RE.fullmatch(value):
            return await self.registry.get(AssetKind.WB).resolve(value)

        return None
