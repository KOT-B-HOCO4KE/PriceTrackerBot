from core.db.session import ensure_sqlite_parent


def test_creates_data_directory(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)

    ensure_sqlite_parent("sqlite+aiosqlite:///data/pricetracker.db")

    assert (tmp_path / "data").is_dir()


def test_skips_in_memory_database(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)

    ensure_sqlite_parent("sqlite+aiosqlite:///:memory:")

    assert not (tmp_path / "data").exists()
