from __future__ import annotations

from collections import defaultdict
from decimal import Decimal

from bot.formatting import (
    dual_money,
    format_change,
    format_money,
    format_pct,
    format_qty,
    quote_marker,
    safe_name,
)
from bot.i18n import Lang
from core.assets.base import PriceQuote
from core.db.models import Position, TrackedAsset
from core.services.portfolio_service import LineView, PortfolioSnapshot

KIND_EMOJI = {
    "currency": "💱",
    "crypto": "🪙",
    "stock": "📈",
    "steam": "🎮",
    "wb": "🛒",
}
KIND_ORDER = ("currency", "crypto", "stock", "steam", "wb")
MAX_MESSAGE = 3800


def kind_emoji(kind: str) -> str:
    return KIND_EMOJI.get(kind, "📌")


def kind_label(kind: str, t: Lang) -> str:
    return t(f"kind.{kind}")


def alert_description(tracked: TrackedAsset, t: Lang, currency: str) -> str:
    if not tracked.alerts_enabled or not tracked.alert_direction:
        return t("assets.card.alert_none")
    if tracked.alert_direction in ("above", "below") and tracked.target_price is not None:
        return t(
            "assets.card.alert_target",
            target=format_money(tracked.target_price, currency),
        )
    if (
        tracked.alert_direction in ("pct_up", "pct_down")
        and tracked.target_change_pct is not None
    ):
        return t(
            "assets.card.alert_pct",
            pct=format_pct(tracked.target_change_pct, signed=False),
            ref=format_money(tracked.alert_reference_price, currency),
        )
    return t("assets.card.alert_none")


def render_preview(
    *,
    name: str,
    symbol: str,
    quote: PriceQuote,
    t: Lang,
    timezone_name: str,
) -> str:
    currency = quote.currency
    lines = [
        t("add.preview.title"),
        "",
        f"{t('add.preview.name', name=safe_name(name))}",
    ]
    if symbol and symbol != name:
        lines.append(f"<code>{safe_name(symbol, 120)}</code>")
    lines.append("")
    lines.append(t("add.preview.price", price=format_money(quote.price, currency)))
    if quote.change_24h_abs is not None or quote.change_24h_pct is not None:
        lines.append(
            t(
                "add.preview.change",
                change=format_change(
                    quote.change_24h_abs, quote.change_24h_pct, currency
                ),
            )
        )
    if quote.market_state == "closed":
        lines.append(t("common.market_closed"))
    if quote.name and quote.name != name:
        lines.append(t("add.preview.source_name", name=safe_name(quote.name)))
    return "\n".join(lines)


def render_quote_line(line: LineView, t: Lang, timezone_name: str) -> str:
    quote = line.quote
    asset = line.asset
    currency = quote.currency or asset.currency
    if quote.price is None:
        price_text = "—"
        change_text = ""
    else:
        price_text = format_money(quote.price, currency)
        change_text = format_change(
            quote.change_24h_abs, quote.change_24h_pct, currency
        )
        if change_text == "—":
            change_text = ""
    marker = quote_marker(quote, t, timezone_name)
    suffix = f" {change_text}" if change_text else ""
    return (
        f"{kind_emoji(asset.kind)} <b>{safe_name(asset.name)}</b> — "
        f"{price_text}{suffix}{marker}"
    )


def unit_price_and_diff(
    line: LineView, currency: str | None = None
) -> tuple[str, str]:
    """Цена за единицу и разница к цене покупки за единицу."""
    quote = line.quote
    currency = currency or line.asset.currency
    price_text = (
        format_money(quote.price, currency)
        if quote.price is not None
        else "—"
    )
    view = line.position
    if quote.price is None or view is None:
        return price_text, "—"

    buy_price = view.position.buy_price
    diff = quote.price - buy_price
    if buy_price:
        diff_text = (
            f"{format_money(diff, currency, signed=True)} "
            f"({format_pct(diff / buy_price * Decimal('100'))})"
        )
    else:
        diff_text = format_money(diff, currency, signed=True)
    return price_text, diff_text


def render_position_lines(
    line: LineView, t: Lang, timezone_name: str
) -> list[str]:
    asset = line.asset
    view = line.position
    assert view is not None
    currency = asset.currency
    quantity = format_qty(view.position.quantity)
    buy_price = format_money(view.position.buy_price, currency)
    value = dual_money(view.current_value, view.current_value_base, currency)
    if view.pnl_base is not None:
        pnl = (
            f"{format_money(view.pnl_base, 'RUB', signed=True)} "
            f"({format_pct(view.pnl_pct)})"
        )
    elif view.pnl is not None:
        pnl = f"{format_money(view.pnl, currency, signed=True)} ({format_pct(view.pnl_pct)})"
    else:
        pnl = "—"
    marker = quote_marker(line.quote, t, timezone_name)
    unit_price, unit_diff = unit_price_and_diff(line)
    return [
        f"▫️ <b>{safe_name(asset.name)}</b> · {quantity} "
        f"{t('common.pieces')} × {buy_price}",
        f"   {t('common.unit_price', price=unit_price)} · "
        f"{t('common.unit_diff', diff=unit_diff)}",
        f"   {t('portfolio.line_value')}: {value} · "
        f"{t('portfolio.line_pnl')}: {pnl}{marker}",
    ]


def render_portfolio(
    snapshot: PortfolioSnapshot,
    t: Lang,
    timezone_name: str,
    *,
    title: str,
) -> list[str]:
    lines: list[str] = [title, ""]

    if not snapshot.lines:
        lines.append(t("portfolio.empty"))
        return chunk_lines(lines)

    lines.append(
        t(
            "portfolio.invested",
            value=format_money(snapshot.invested_base, "RUB"),
        )
    )
    lines.append(
        t(
            "portfolio.current",
            value=format_money(snapshot.current_value_base, "RUB"),
        )
    )
    lines.append(
        t(
            "portfolio.unrealized",
            value=format_money(snapshot.unrealized_base, "RUB", signed=True),
            pct=format_pct(snapshot.unrealized_pct),
        )
    )
    lines.append(
        t(
            "portfolio.realized",
            value=format_money(snapshot.realized_base, "RUB", signed=True),
        )
    )
    lines.append(
        t(
            "portfolio.total",
            value=format_money(snapshot.total_base, "RUB", signed=True),
        )
    )
    if snapshot.watch_count:
        lines.append(
            t("portfolio.watch_count", count=snapshot.watch_count)
        )
    if snapshot.skipped:
        lines.append(t("portfolio.skipped", count=snapshot.skipped))

    grouped: dict[str, list[LineView]] = defaultdict(list)
    for line in snapshot.lines:
        if line.position is not None:
            grouped[line.asset.kind].append(line)

    if grouped:
        lines.append("")
        lines.append(t("portfolio.positions_title"))
        for kind in KIND_ORDER:
            group = grouped.get(kind)
            if not group:
                continue
            group_value = sum(
                (
                    line.position.current_value_base
                    for line in group
                    if line.position and line.position.current_value_base is not None
                ),
                Decimal("0"),
            )
            lines.append("")
            lines.append(
                f"{kind_emoji(kind)} <b>{kind_label(kind, t)}</b> — "
                f"{format_money(group_value, 'RUB')}"
            )
            for line in group:
                lines.extend(render_position_lines(line, t, timezone_name))

    watch = [line for line in snapshot.lines if line.position is None]
    if watch:
        lines.append("")
        lines.append(t("portfolio.watch_title"))
        for line in watch:
            lines.append(render_quote_line(line, t, timezone_name))

    return chunk_lines(lines)


def render_asset_card(
    line: LineView, t: Lang, timezone_name: str
) -> str:
    asset = line.asset
    quote = line.quote
    currency = quote.currency or asset.currency
    lines: list[str] = [
        f"{kind_emoji(asset.kind)} <b>{safe_name(asset.name)}</b>",
    ]
    if (
        asset.symbol
        and asset.symbol != asset.name
        and asset.kind != "steam"
    ):
        lines.append(f"<code>{safe_name(asset.symbol, 120)}</code>")

    lines.append("")
    if quote.price is None:
        lines.append(t("assets.card.price", price=t("common.unavailable")))
    else:
        lines.append(
            t("assets.card.price", price=format_money(quote.price, currency))
        )
        change = format_change(
            quote.change_24h_abs, quote.change_24h_pct, currency
        )
        if change != "—":
            lines.append(t("assets.card.change", change=change))
    if quote.stale and quote.fetched_at is not None:
        from bot.formatting import format_time

        lines.append(
            "⚠️ "
            + t(
                "common.stale",
                time=format_time(quote.fetched_at, timezone_name),
            )
        )
    elif quote.fetched_at is not None:
        from bot.formatting import format_time

        lines.append(
            t(
                "common.updated",
                time=format_time(quote.fetched_at, timezone_name),
            )
        )
    if quote.market_state == "closed":
        lines.append(t("common.market_closed"))

    if line.position is not None:
        view = line.position
        _, unit_diff = unit_price_and_diff(line, currency)
        lines.append("")
        lines.append(t("assets.card.position"))
        lines.append(
            t("assets.card.qty", qty=format_qty(view.position.quantity))
        )
        lines.append(
            t(
                "assets.card.buy_price",
                price=format_money(view.position.buy_price, currency),
            )
        )
        lines.append(t("common.unit_diff", diff=unit_diff))
        lines.append(
            t(
                "assets.card.invested",
                value=dual_money(
                    view.invested, view.invested_base, currency
                ),
            )
        )
        lines.append(
            t(
                "assets.card.value",
                value=dual_money(
                    view.current_value, view.current_value_base, currency
                ),
            )
        )
        if view.pnl_base is not None:
            pnl_text = (
                f"{format_money(view.pnl_base, 'RUB', signed=True)} "
                f"({format_pct(view.pnl_pct)})"
            )
        elif view.pnl is not None:
            pnl_text = (
                f"{format_money(view.pnl, currency, signed=True)} "
                f"({format_pct(view.pnl_pct)})"
            )
        else:
            pnl_text = "—"
        lines.append(t("assets.card.pnl", pnl=pnl_text))
        if view.sell_fee is not None:
            lines.append(
                t(
                    "assets.card.sell_fee",
                    pct=format_pct(view.position.sell_fee_pct, signed=False),
                    fee=format_money(view.sell_fee, currency),
                )
            )

    lines.append("")
    lines.append(t("assets.card.alert"))
    lines.append(
        alert_description(line.tracked, t, currency)
    )
    return "\n".join(lines)


def render_sold(
    positions: list[Position],
    realized_total: Decimal,
    t: Lang,
    timezone_name: str,
) -> list[str]:
    lines = [t("portfolio.sold_title"), ""]
    if not positions:
        lines.append(t("portfolio.sold_empty"))
        return chunk_lines(lines)

    for position in positions:
        tracked = position.tracked_asset
        asset = tracked.asset if tracked else None
        name = asset.name if asset else t("common.asset")
        currency = asset.currency if asset else "RUB"
        pnl_value = position.realized_pnl_base
        pnl_text = (
            format_money(pnl_value, "RUB", signed=True)
            if pnl_value is not None
            else format_money(position.realized_pnl, currency, signed=True)
        )
        lines.append(
            t(
                "portfolio.sold_line",
                name=safe_name(name),
                qty=format_qty(position.quantity),
                price=format_money(position.sell_price, currency),
                pnl=pnl_text,
            )
        )
    lines.append("")
    lines.append(
        t(
            "portfolio.sold_total",
            value=format_money(realized_total, "RUB", signed=True),
        )
    )
    return chunk_lines(lines)


def render_alert_notification(
    tracked: TrackedAsset,
    quote,
    t: Lang,
    timezone_name: str,
) -> str:
    asset = tracked.asset
    currency = quote.currency or asset.currency
    lines = [t("alerts.triggered_title"), ""]
    if tracked.alert_direction in ("above", "below"):
        lines.append(
            t(
                "alerts.triggered_target",
                name=safe_name(asset.name),
                price=format_money(quote.price, currency),
                target=format_money(tracked.target_price, currency),
            )
        )
    else:
        change_pct = None
        if tracked.alert_reference_price:
            change_pct = (
                (quote.price - tracked.alert_reference_price)
                / tracked.alert_reference_price
                * Decimal("100")
            )
        lines.append(
            t(
                "alerts.triggered_pct",
                name=safe_name(asset.name),
                price=format_money(quote.price, currency),
                change=format_pct(change_pct),
                ref=format_money(tracked.alert_reference_price, currency),
            )
        )
    lines.append("")
    lines.append(t("alerts.off_hint"))
    return "\n".join(lines)


def chunk_lines(lines: list[str], limit: int = MAX_MESSAGE) -> list[str]:
    chunks: list[str] = []
    current = ""
    for line in lines:
        addition = line if not current else "\n" + line
        if current and len(current) + len(addition) > limit:
            chunks.append(current)
            current = line
        else:
            current += addition
    if current:
        chunks.append(current)
    return chunks
