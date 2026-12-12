from unittest.mock import MagicMock

import pytest

from app import asset_api as api


@pytest.fixture
def client():
    api.app.config["TESTING"] = True
    return api.app.test_client()


def mock_database(monkeypatch):
    """Create a mock MySQL connection and cursor; no real DB is used."""
    conn = MagicMock()
    cursor = MagicMock()
    conn.cursor.return_value = cursor
    monkeypatch.setattr(api, "get_db", lambda: conn)
    return conn, cursor


def test_health_success(client, monkeypatch):
    conn, _ = mock_database(monkeypatch)

    response = client.get("/health")

    assert response.status_code == 200
    assert response.get_json()["status"] == "healthy"
    conn.close.assert_called_once()


def test_health_database_unavailable(client, monkeypatch):
    def database_error():
        raise api.Error("database unavailable")

    monkeypatch.setattr(api, "get_db", database_error)

    response = client.get("/health")

    assert response.status_code == 503
    assert response.get_json()["status"] == "unhealthy"


def test_dashboard_returns_counts(client, monkeypatch):
    _, cursor = mock_database(monkeypatch)
    cursor.fetchone.side_effect = [
        {"total_assets": 5},
        {"total_incidents": 3},
    ]
    cursor.fetchall.side_effect = [
        [{"status": "Available", "count": 2}],
        [{"status": "Open", "count": 3}],
    ]

    response = client.get("/api/dashboard")

    assert response.status_code == 200
    data = response.get_json()
    assert data["total_assets"] == 5
    assert data["total_incidents"] == 3
    assert data["asset_status"][0]["status"] == "Available"
    assert data["incident_status"][0]["status"] == "Open"


def test_list_assets(client, monkeypatch):
    _, cursor = mock_database(monkeypatch)
    cursor.fetchall.return_value = [
        {"asset_id": 10, "asset_tag": "NX-LAP-010", "asset_name": "Test Laptop"}
    ]

    response = client.get("/api/assets")

    assert response.status_code == 200
    assert response.get_json()[0]["asset_tag"] == "NX-LAP-010"


def test_create_asset_requires_mandatory_fields(client):
    response = client.post("/api/assets", json={"asset_name": "Test Laptop"})

    assert response.status_code == 400
    assert "asset_tag" in response.get_json()["fields"]
    assert "category" in response.get_json()["fields"]


def test_create_asset_success(client, monkeypatch):
    conn, cursor = mock_database(monkeypatch)
    cursor.lastrowid = 101

    response = client.post(
        "/api/assets",
        json={
            "asset_tag": "NX-LAP-101",
            "asset_name": "Test Laptop",
            "category": "Laptop",
        },
    )

    assert response.status_code == 201
    assert response.get_json()["asset_id"] == 101
    conn.commit.assert_called_once()


def test_get_asset_not_found(client, monkeypatch):
    _, cursor = mock_database(monkeypatch)
    cursor.fetchone.return_value = None

    response = client.get("/api/assets/99999")

    assert response.status_code == 404
    assert response.get_json()["error"] == "Asset not found"


def test_update_asset_rejects_empty_update(client):
    response = client.put("/api/assets/10", json={})

    assert response.status_code == 400
    assert response.get_json()["error"] == "No valid fields supplied"


def test_create_incident_requires_mandatory_fields(client):
    response = client.post("/api/incidents", json={"description": "Test issue"})

    assert response.status_code == 400
    assert "ticket_number" in response.get_json()["fields"]
    assert "title" in response.get_json()["fields"]


def test_create_incident_success(client, monkeypatch):
    conn, cursor = mock_database(monkeypatch)
    cursor.lastrowid = 201

    response = client.post(
        "/api/incidents",
        json={
            "ticket_number": "NX-INC-201",
            "title": "Network connectivity issue",
            "priority": "High",
            "requested_by": "IT Operations",
        },
    )

    assert response.status_code == 201
    assert response.get_json()["incident_id"] == 201
    conn.commit.assert_called_once()


def test_update_incident_rejects_invalid_status(client):
    response = client.put(
        "/api/incidents/201/status",
        json={"status": "Waiting"},
    )

    assert response.status_code == 400
    assert response.get_json()["error"] == "Invalid status"


def test_update_incident_status_success(client, monkeypatch):
    conn, cursor = mock_database(monkeypatch)
    cursor.rowcount = 1

    response = client.put(
        "/api/incidents/201/status",
        json={"status": "Resolved"},
    )

    assert response.status_code == 200
    assert response.get_json()["status"] == "Resolved"
    conn.commit.assert_called_once()


def test_list_incidents(client, monkeypatch):
    _, cursor = mock_database(monkeypatch)
    cursor.fetchall.return_value = [
        {
            "incident_id": 201,
            "ticket_number": "NX-INC-201",
            "title": "Network connectivity issue",
            "asset_tag": None,
            "asset_name": None,
        }
    ]

    response = client.get("/api/incidents")

    assert response.status_code == 200
    assert response.get_json()[0]["ticket_number"] == "NX-INC-201"


def test_list_audit_logs(client, monkeypatch):
    _, cursor = mock_database(monkeypatch)
    cursor.fetchall.return_value = [
        {
            "audit_id": 1,
            "actor": "system",
            "action": "CREATE",
            "entity_type": "asset",
            "entity_id": 101,
            "details": "Created test asset",
        }
    ]

    response = client.get("/api/audit-logs")

    assert response.status_code == 200
    assert response.get_json()[0]["action"] == "CREATE"
