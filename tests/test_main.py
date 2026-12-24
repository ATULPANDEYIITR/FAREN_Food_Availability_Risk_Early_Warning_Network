from fastapi.testclient import TestClient

from faren.api import create_app
from faren.config import Settings


def test_project_application_starts(tmp_path):
    app = create_app(Settings(database_path=tmp_path / "app.sqlite3", demo_data_enabled=False))
    response = TestClient(app).get("/api/v1/health")
    assert response.status_code == 200
    assert response.json()["service"] == "FAREN"
