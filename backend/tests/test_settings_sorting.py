from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.db import migrations
from app.db.connection import Database
from app.repositories.settings import SettingsRepository


def test_drive_defaults_and_reset_use_newest_first(client: TestClient) -> None:
    drive = client.get("/api/v1/settings").json()["drive"]
    assert drive["sort_by"] == "modified_time"
    assert drive["sort_order"] == "desc"
    assert drive["folders_first"] is False

    settings = client.get("/api/v1/settings").json()
    settings["drive"].update(sort_by="size", sort_order="asc", folders_first=True)
    assert client.put("/api/v1/settings", json=settings).status_code == 200
    reset = client.post("/api/v1/settings/drive/reset").json()["drive"]
    assert reset == drive


@pytest.mark.parametrize(
    ("drive", "expected"),
    [
        (
            {"sort_by": "name", "sort_order": "asc", "folders_first": True},
            {"sort_by": "modified_time", "sort_order": "desc", "folders_first": False},
        ),
        ({}, {"sort_by": "modified_time", "sort_order": "desc", "folders_first": False}),
        (
            {"sort_by": "size", "sort_order": "asc", "folders_first": True},
            {"sort_by": "size", "sort_order": "asc", "folders_first": True},
        ),
        (
            {"sort_by": "created_time", "sort_order": "desc", "folders_first": False},
            {"sort_by": "created_time", "sort_order": "desc", "folders_first": False},
        ),
        (
            {"sort_by": "name", "sort_order": "desc", "folders_first": True},
            {"sort_by": "name", "sort_order": "desc", "folders_first": True},
        ),
        (
            {"sort_by": "name", "sort_order": "asc", "folders_first": False},
            {"sort_by": "name", "sort_order": "asc", "folders_first": False},
        ),
    ],
)
def test_sort_migration_preserves_other_settings_and_runs_once(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    drive: dict[str, object],
    expected: dict[str, object],
) -> None:
    db = Database(tmp_path / "settings.sqlite3")
    try:
        with monkeypatch.context() as legacy:
            # Sort defaults changed in migration 5, regardless of later schema additions.
            legacy.setattr(migrations, "MIGRATIONS", migrations.MIGRATIONS[:4])
            migrations.apply_migrations(db)
        repo = SettingsRepository(db)
        repo.save({"drive": {**drive, "page_size": 300}, "ui": {"theme": "dark"}})
        migrations.apply_migrations(db)
        assert repo.load() == {
            "drive": {**expected, "page_size": 300},
            "ui": {"theme": "dark"},
        }

        selected: dict[str, object] = {
            "drive": {"sort_by": "name", "sort_order": "asc", "folders_first": True}
        }
        repo.save(selected)
        migrations.apply_migrations(db)
        assert repo.load() == selected
    finally:
        db.close()
