from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import quote

from bot.i18n import I18n
from bot.keyboards import (
    settings as settings_keyboard,
    timezone_choices,
)

ROOT = Path(__file__).resolve().parents[1]


def test_language_placeholder_does_not_collide_with_method_argument():
    i18n = I18n(ROOT / "locales")
    lang = i18n.lang("ru")

    text = lang("settings.language", language="Русский")

    assert "Русский" in text


def test_settings_keyboard_renders_with_language_placeholder():
    i18n = I18n(ROOT / "locales")
    user = SimpleNamespace(
        language="ru",
        digest_enabled=True,
        digest_hour=10,
        digest_minute=0,
        timezone="Europe/Moscow",
        default_fee_pct=Decimal("0"),
    )

    keyboard = settings_keyboard(i18n.lang("ru"), user)

    assert keyboard.inline_keyboard
    assert any(
        "Русский" in button.text
        for row in keyboard.inline_keyboard
        for button in row
    )


def test_timezone_keyboard_uses_utc_offsets():
    i18n = I18n(ROOT / "locales")
    lang = i18n.lang("ru")

    markup = timezone_choices(lang)
    buttons = [button for row in markup.inline_keyboard for button in row]

    assert any(button.text == "UTC+3 (Москва)" for button in buttons)
    assert any(
        button.callback_data
        == f"settings:settz:{quote('UTC+3', safe='')}"
        for button in buttons
    )


def test_settings_shows_utc_offset_for_moscow():
    i18n = I18n(ROOT / "locales")
    user = SimpleNamespace(
        language="ru",
        digest_enabled=True,
        digest_hour=10,
        digest_minute=0,
        timezone="Europe/Moscow",
        default_fee_pct=Decimal("0"),
    )

    markup = settings_keyboard(i18n.lang("ru"), user)

    assert any(
        "UTC+3" in button.text
        for row in markup.inline_keyboard
        for button in row
    )
