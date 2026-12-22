import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_static_locale_keys_exist():
    source = "\n".join(
        path.read_text(encoding="utf-8")
        for path in (ROOT / "bot").rglob("*.py")
    )
    keys = set(
        re.findall(
            r"\bt\(\s*[\"']([a-z_]+\.[a-z_.]+)[\"']",
            source,
            re.S,
        )
    )
    keys |= set(
        re.findall(
            r"_\(\s*[\"']([a-z_]+\.[a-z_.]+)[\"']",
            source,
            re.S,
        )
    )

    catalog = json.loads(
        (ROOT / "locales" / "ru.json").read_text(encoding="utf-8")
    )
    missing = sorted(key for key in keys if key not in catalog)
    assert not missing, f"Нет переводов: {missing}"
