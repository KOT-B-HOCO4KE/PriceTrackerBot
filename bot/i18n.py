from __future__ import annotations

import json
import logging
from pathlib import Path

log = logging.getLogger(__name__)


def plural_category(language: str, count: int) -> str:
    number = abs(int(count))
    if language.startswith("ru"):
        if number % 10 == 1 and number % 100 != 11:
            return "one"
        if 2 <= number % 10 <= 4 and not 12 <= number % 100 <= 14:
            return "few"
        return "many"
    return "one" if number == 1 else "other"


class I18n:
    def __init__(self, locales_dir: str | Path, default_language: str = "ru") -> None:
        self.locales_dir = Path(locales_dir)
        self.default_language = default_language
        self.catalogs: dict[str, dict[str, str]] = {}

        for path in sorted(self.locales_dir.glob("*.json")):
            with path.open("r", encoding="utf-8") as handle:
                payload = json.load(handle)
            if isinstance(payload, dict):
                self.catalogs[path.stem] = {
                    str(key): str(value) for key, value in payload.items()
                }

        if default_language not in self.catalogs:
            raise RuntimeError(
                f"Не найден файл локализации locales/{default_language}.json"
            )

    def languages(self) -> list[str]:
        return sorted(self.catalogs)

    def t(self, lang_code: str, key: str, /, **kwargs) -> str:
        catalog = (
            self.catalogs.get(lang_code)
            or self.catalogs[self.default_language]
        )
        template = catalog.get(key)
        if template is None:
            template = self.catalogs[self.default_language].get(key, key)
        try:
            return template.format(**kwargs)
        except (KeyError, IndexError) as exc:
            log.warning("Ошибка форматирования строки %s: %s", key, exc)
            return template

    def lang(self, language: str) -> "Lang":
        return Lang(self, language)


class Lang:
    def __init__(self, i18n: I18n, language: str) -> None:
        self.i18n = i18n
        self.language = language

    def __call__(self, key: str, **kwargs) -> str:
        return self.i18n.t(self.language, key, **kwargs)

    def plural(self, key: str, count: int, **kwargs) -> str:
        category = plural_category(self.language, count)
        for suffix in (category, "other", "many"):
            full_key = f"{key}.{suffix}"
            text = self.i18n.t(self.language, full_key, count=count, **kwargs)
            if text != full_key:
                return text
        return self.i18n.t(self.language, key, count=count, **kwargs)
