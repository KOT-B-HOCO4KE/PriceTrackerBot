import asyncio
import inspect
from decimal import Decimal
from types import SimpleNamespace

from bot.handlers import my_assets
from bot.handlers.add_asset import AddAsset, _ask_alert
from bot.handlers.my_assets import (
    AddPurchase,
    AssetAlert,
    SellAsset,
    _valid_fee,
)
from bot.handlers.settings import SettingsState
from bot.i18n import I18n
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

EXPECTED_STATES = {
    AddAsset: (
        "waiting_query",
        "results",
        "preview",
        "buy_price",
        "buy_qty",
        "buy_fee",
        "alert",
        "alert_target",
        "alert_pct",
    ),
    AddPurchase: ("waiting_price", "waiting_qty", "waiting_fee"),
    SellAsset: ("waiting_price",),
    AssetAlert: ("waiting_target", "waiting_pct"),
    SettingsState: ("waiting_time", "waiting_tz", "waiting_fee"),
}


def test_all_fsm_states_are_defined():
    for group, names in EXPECTED_STATES.items():
        for name in names:
            assert hasattr(group, name), f"Не найден state {group.__name__}.{name}"


def test_menu_assets_callback_is_handled():
    async def matches(data: str) -> bool:
        event = SimpleNamespace(data=data)
        for handler in my_assets.router.callback_query.handlers:
            if handler.callback.__name__ != "list_assets":
                continue
            for filter_object in handler.filters:
                result = filter_object.magic.resolve(event)
                if inspect.isawaitable(result):
                    result = await result
                if result:
                    return True
        return False

    assert asyncio.run(matches("menu:assets"))
    assert asyncio.run(matches("assets:page:0"))


class _FakeState:
    def __init__(self) -> None:
        self.state = None

    async def set_state(self, state):  # noqa: ANN001
        self.state = state


class _FakeEvent:
    async def answer(self, text, reply_markup=None):  # noqa: ANN001
        self.text = text


def test_ask_alert_sets_existing_state():
    async def scenario() -> None:
        state = _FakeState()
        i18n = I18n(ROOT / "locales")
        await _ask_alert(_FakeEvent(), state, i18n.lang("ru"))
        assert state.state == AddAsset.alert

    asyncio.run(scenario())


def test_valid_fee_helper():
    assert _valid_fee(Decimal("0.5")) == Decimal("0.5")
    assert _valid_fee(Decimal("0")) == Decimal("0")
    assert _valid_fee(None) is None
    assert _valid_fee(Decimal("-1")) is None
    assert _valid_fee(Decimal("101")) is None
