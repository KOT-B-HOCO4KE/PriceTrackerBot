from __future__ import annotations

from urllib.parse import quote

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from bot.formatting import format_pct
from bot.i18n import Lang
from core.timeutil import timezone_display
from core.utils import clamp_text

POPULAR_PAIRS = ("USD/RUB", "EUR/RUB", "EUR/USD", "USD/CNY", "USD/KZT")
POPULAR_CRYPTO = ("BTC/USDT", "ETH/USDT", "SOL/USDT", "TON/USDT", "XRP/USDT")
POPULAR_STOCKS = ("SBER", "GAZP", "AAPL", "TSLA", "MSFT")
TIME_PRESETS = ("08:00", "09:00", "10:00", "12:00", "18:00", "20:00", "21:00")
FEE_PRESETS = ("0", "0.1", "0.5", "1")
QUANTITY_PRESETS = ("1", "5", "10", "100")

TIMEZONE_CHOICES: tuple[str, ...] = (
    "UTC-8",
    "UTC-5",
    "UTC-3",
    "UTC+0",
    "UTC+1",
    "UTC+2",
    "UTC+3",
    "UTC+4",
    "UTC+5",
    "UTC+5:30",
    "UTC+6",
    "UTC+7",
    "UTC+8",
    "UTC+9",
    "UTC+10",
    "UTC+12",
)


def button(text: str, callback_data: str) -> InlineKeyboardButton:
    return InlineKeyboardButton(text=clamp_text(text, 60), callback_data=callback_data)


def keyboard(rows: list[list[InlineKeyboardButton]]) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=rows)


def main_menu(t: Lang) -> InlineKeyboardMarkup:
    return keyboard(
        [
            [button(t("menu.portfolio"), "menu:portfolio"), button(t("menu.add"), "menu:add")],
            [button(t("menu.assets"), "menu:assets"), button(t("menu.settings"), "menu:settings")],
            [button(t("menu.help"), "menu:help")],
        ]
    )


def add_kinds(t: Lang) -> InlineKeyboardMarkup:
    return keyboard(
        [
            [button(t("kind.currency"), "addkind:currency"), button(t("kind.crypto"), "addkind:crypto")],
            [button(t("kind.stock"), "addkind:stock"), button(t("kind.steam"), "addkind:steam")],
            [button(t("kind.wb"), "addkind:wb"), button(t("kind.auto"), "addkind:auto")],
            [button(t("menu.main"), "menu:main")],
        ]
    )


def popular_pairs(t: Lang) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    for index in range(0, len(POPULAR_PAIRS), 2):
        chunk = POPULAR_PAIRS[index : index + 2]
        rows.append([button(pair, f"addpair:{pair}") for pair in chunk])
    rows.append([button(t("add.custom_pair"), "addcustom:currency")])
    rows.append([button(t("common.back"), "menu:add")])
    return keyboard(rows)


def popular_crypto(t: Lang) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    for index in range(0, len(POPULAR_CRYPTO), 2):
        chunk = POPULAR_CRYPTO[index : index + 2]
        rows.append(
            [
                button(pair, f"addsym:crypto:{pair.replace('/', '')}")
                for pair in chunk
            ]
        )
    rows.append([button(t("add.custom_pair"), "addcustom:crypto")])
    rows.append([button(t("common.back"), "menu:add")])
    return keyboard(rows)


def popular_stocks(t: Lang) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    for index in range(0, len(POPULAR_STOCKS), 2):
        chunk = POPULAR_STOCKS[index : index + 2]
        rows.append(
            [button(ticker, f"addsym:stock:{ticker}") for ticker in chunk]
        )
    rows.append([button(t("add.ticker_manual"), "addcustom:stock")])
    rows.append([button(t("common.back"), "menu:add")])
    return keyboard(rows)


def prompt_keyboard(t: Lang) -> InlineKeyboardMarkup:
    return keyboard(
        [
            [button(t("common.back"), "menu:add")],
            [button(t("common.cancel"), "add:cancel")],
        ]
    )


def preview_keyboard(t: Lang) -> InlineKeyboardMarkup:
    return keyboard(
        [
            [button(t("add.btn.watch"), "add:mode:watch")],
            [button(t("add.btn.buy"), "add:mode:buy")],
            [button(t("add.btn.other"), "add:other"), button(t("common.cancel"), "add:cancel")],
        ]
    )


def search_results(t: Lang, labels: list[str]) -> InlineKeyboardMarkup:
    rows = [
        [button(label, f"addres:{index}")]
        for index, label in enumerate(labels)
    ]
    rows.append([button(t("common.back"), "menu:add")])
    return keyboard(rows)


def market_price(t: Lang, price: str) -> InlineKeyboardMarkup:
    return keyboard(
        [
            [button(t("add.btn.market_price", price=price), "add:price:market")],
            [button(t("common.cancel"), "add:cancel")],
        ]
    )


def quantities(t: Lang) -> InlineKeyboardMarkup:
    rows = [
        [
            button(value, f"add:qty:{value}")
            for value in QUANTITY_PRESETS
        ],
        [button(t("common.custom"), "add:qty:custom")],
        [button(t("common.cancel"), "add:cancel")],
    ]
    return keyboard(rows)


def fees(
    t: Lang, default_fee_pct=None  # noqa: ANN001
) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    if default_fee_pct is not None:
        rows.append(
            [
                button(
                    t(
                        "add.fee_default",
                        pct=format_pct(default_fee_pct, signed=False),
                    ),
                    "add:fee:default",
                )
            ]
        )
    rows.append(
        [
            button(f"{value}%", f"add:fee:{value}")
            for value in FEE_PRESETS
        ]
    )
    rows.append([button(t("common.custom"), "add:fee:custom")])
    rows.append([button(t("common.cancel"), "add:cancel")])
    return keyboard(rows)


def alerts(t: Lang) -> InlineKeyboardMarkup:
    return keyboard(
        [
            [button(t("add.alert.target"), "add:alert:target")],
            [
                button(t("add.alert.pct_up", pct=5), "add:alert:pct:up:5"),
                button(t("add.alert.pct_down", pct=5), "add:alert:pct:down:5"),
            ],
            [
                button(t("add.alert.pct_up", pct=10), "add:alert:pct:up:10"),
                button(t("add.alert.pct_down", pct=10), "add:alert:pct:down:10"),
            ],
            [button(t("add.alert.custom_pct"), "add:alert:pct:custom")],
            [button(t("add.alert.no"), "add:alert:skip")],
            [button(t("common.cancel"), "add:cancel")],
        ]
    )


def alert_config(t: Lang, tracked_id: int) -> InlineKeyboardMarkup:
    return keyboard(
        [
            [button(t("assets.alert.set_target"), f"alertcfg:target:{tracked_id}")],
            [button(t("assets.alert.set_pct"), f"alertcfg:pct:{tracked_id}")],
            [button(t("assets.alert.off"), f"alertcfg:off:{tracked_id}")],
            [button(t("common.back"), f"asset:card:{tracked_id}")],
        ]
    )


def asset_card(t: Lang, tracked_id: int, has_position: bool) -> InlineKeyboardMarkup:
    rows = [
        [
            button(
                t(
                    "assets.btn.buy_more"
                    if has_position
                    else "assets.btn.add_position"
                ),
                f"asset:addpos:{tracked_id}",
            )
        ],
        [button(t("assets.btn.alert"), f"asset:alert:{tracked_id}")],
    ]
    if has_position:
        rows.append(
            [
                button(t("assets.btn.sell"), f"asset:sell:{tracked_id}"),
                button(t("assets.btn.delete_pos"), f"asset:delpos:{tracked_id}"),
            ]
        )
    rows.append([button(t("assets.btn.delete"), f"asset:delete:{tracked_id}")])
    rows.append(
        [
            button(t("assets.btn.to_list"), "assets:page:0"),
            button(t("menu.main"), "menu:main"),
        ]
    )
    return keyboard(rows)


def assets_page(
    t: Lang,
    entries: list[tuple[int, str]],
    page: int,
    pages: int,
) -> InlineKeyboardMarkup:
    rows = [
        [button(label, f"asset:card:{tracked_id}")]
        for tracked_id, label in entries
    ]
    navigation = []
    if page > 0:
        navigation.append(button("◀️", f"assets:page:{page - 1}"))
    if page + 1 < pages:
        navigation.append(button("▶️", f"assets:page:{page + 1}"))
    if navigation:
        rows.append(navigation)
    rows.append(
        [
            button(t("menu.add"), "menu:add"),
            button(t("menu.main"), "menu:main"),
        ]
    )
    return keyboard(rows)


def delete_asset_confirm(t: Lang, tracked_id: int) -> InlineKeyboardMarkup:
    return keyboard(
        [
            [button(t("common.yes_delete"), f"asset:delasset:{tracked_id}")],
            [button(t("common.no"), f"asset:card:{tracked_id}")],
        ]
    )


def delete_position_confirm(t: Lang, tracked_id: int) -> InlineKeyboardMarkup:
    return keyboard(
        [
            [button(t("common.yes_delete"), f"asset:delposok:{tracked_id}")],
            [button(t("common.no"), f"asset:card:{tracked_id}")],
        ]
    )


def sell_confirm(t: Lang, tracked_id: int) -> InlineKeyboardMarkup:
    return keyboard(
        [
            [button(t("assets.sell.confirm_btn"), f"sell:confirm:{tracked_id}")],
            [button(t("assets.sell.custom_price"), f"sell:custom:{tracked_id}")],
            [button(t("common.back"), f"asset:card:{tracked_id}")],
        ]
    )


def portfolio(t: Lang) -> InlineKeyboardMarkup:
    return keyboard(
        [
            [
                button(t("common.refresh"), "portfolio:refresh"),
                button(t("portfolio.btn_sold"), "portfolio:sold"),
            ],
            [button(t("menu.main"), "menu:main")],
        ]
    )


def sold_back(t: Lang) -> InlineKeyboardMarkup:
    return keyboard(
        [
            [button(t("common.back"), "portfolio:refresh")],
            [button(t("menu.main"), "menu:main")],
        ]
    )


def settings(t: Lang, user) -> InlineKeyboardMarkup:  # noqa: ANN001
    state = t("settings.on") if user.digest_enabled else t("settings.off")
    return keyboard(
        [
            [button(t("settings.toggle", state=state), "settings:toggle")],
            [
                button(
                    t("settings.time", time=f"{user.digest_hour:02d}:{user.digest_minute:02d}"),
                    "settings:time",
                )
            ],
            [
                button(
                    t(
                        "settings.tz",
                        tz=timezone_display(user.timezone),
                    ),
                    "settings:tz",
                )
            ],
            [
                button(
                    t(
                        "settings.fee",
                        fee=format_pct(user.default_fee_pct, signed=False),
                    ),
                    "settings:fee",
                )
            ],
            [
                button(
                    t(
                        "settings.language",
                        language=t(f"language.{user.language}"),
                    ),
                    "settings:lang",
                )
            ],
            [button(t("menu.main"), "menu:main")],
        ]
    )


def time_choices(t: Lang) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    for index in range(0, len(TIME_PRESETS), 3):
        chunk = TIME_PRESETS[index : index + 3]
        rows.append(
            [
                button(value, f"settings:settime:{value.replace(':', '')}")
                for value in chunk
            ]
        )
    rows.append([button(t("settings.custom_time"), "settings:time:custom")])
    rows.append([button(t("common.back"), "settings:open")])
    return keyboard(rows)


def timezone_choices(t: Lang) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    current_row: list[InlineKeyboardButton] = []
    for value in TIMEZONE_CHOICES:
        if value == "UTC+3":
            label = t("tz.moscow")
        else:
            label = value.replace("-", "−")
        encoded = quote(value, safe="")
        current_row.append(button(label, f"settings:settz:{encoded}"))
        if len(current_row) == 2:
            rows.append(current_row)
            current_row = []
    if current_row:
        rows.append(current_row)
    rows.append([button(t("settings.custom_tz"), "settings:tz:custom")])
    rows.append([button(t("common.back"), "settings:open")])
    return keyboard(rows)


def fee_choices(t: Lang) -> InlineKeyboardMarkup:
    rows = [
        [
            button(f"{value}%", f"settings:setfee:{value}")
            for value in FEE_PRESETS
        ],
        [button(t("settings.custom_fee"), "settings:fee:custom")],
        [button(t("common.back"), "settings:open")],
    ]
    return keyboard(rows)


def back_to_main(t: Lang) -> InlineKeyboardMarkup:
    return keyboard([[button(t("menu.main"), "menu:main")]])


def back_to_assets(t: Lang) -> InlineKeyboardMarkup:
    return keyboard(
        [
            [button(t("assets.btn.to_list"), "assets:page:0")],
            [button(t("menu.main"), "menu:main")],
        ]
    )


def cancel_only(t: Lang) -> InlineKeyboardMarkup:
    return keyboard([[button(t("common.cancel"), "add:cancel")]])


def back_and_cancel(t: Lang, back_text: str, back_data: str) -> InlineKeyboardMarkup:
    return keyboard(
        [
            [button(back_text, back_data)],
            [button(t("common.cancel"), "add:cancel")],
        ]
    )


def settings_back(t: Lang) -> InlineKeyboardMarkup:
    return keyboard([[button(t("common.back"), "settings:open")]])


def help_back(t: Lang) -> InlineKeyboardMarkup:
    return keyboard([[button(t("common.back"), "menu:main")]])
