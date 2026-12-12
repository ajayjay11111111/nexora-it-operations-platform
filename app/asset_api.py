import os
from datetime import date, datetime
from flask import Flask, request, jsonify, session
import mysql.connector
from mysql.connector import Error

app = Flask(__name__)

# Secure session configuration. FLASK_SECRET_KEY must come from Kubernetes Secret.
app.config.update(
    SECRET_KEY=os.getenv("FLASK_SECRET_KEY"),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.getenv("SESSION_COOKIE_SECURE", "false").lower() == "true",
    PERMANENT_SESSION_LIFETIME=__import__("datetime").timedelta(hours=8),
)

try:
    from .auth import auth_bp, require_auth
except ImportError:
    from auth import auth_bp, require_auth
app.register_blueprint(auth_bp)


@app.before_request
def protect_api_mutations_with_csrf():
    if (
        request.path.startswith("/api/")
        and request.method in ("POST", "PUT", "PATCH", "DELETE")
    ):
        supplied = request.headers.get("X-CSRF-Token", "")
        expected = session.get("csrf_token", "")
        import secrets
        if not expected or not secrets.compare_digest(supplied, expected):
            return jsonify({"error": "Invalid CSRF token"}), 403

def get_db():
    return mysql.connector.connect(
        host=os.getenv("DB_HOST", "127.0.0.1"),
        port=int(os.getenv("DB_PORT", "3306")),
        user=os.getenv("DB_USER", "nexora_user"),
        password=os.getenv("DB_PASSWORD", ""),
        database=os.getenv("DB_NAME", "nexora_ops_db")
    )

def serialize(row):
    if not row:
        return row
    return {
        key: value.isoformat() if isinstance(value, (date, datetime)) else value
        for key, value in row.items()
    }

def audit(cursor, actor, action, entity_type, entity_id, details):
    cursor.execute(
        """
        INSERT INTO audit_logs
        (actor, action, entity_type, entity_id, details)
        VALUES (%s, %s, %s, %s, %s)
        """,
        (actor, action, entity_type, entity_id, details)
    )

@app.get("/health")
def health():
    try:
        conn = get_db()
        conn.close()
        return jsonify({"status": "healthy", "application": "Nexora IT Operations Platform"}), 200
    except Error:
        return jsonify({"status": "unhealthy", "database": "unavailable"}), 503

@app.get("/api/dashboard")
@require_auth("dashboard.view")
def dashboard():
    conn = get_db()
    cursor = conn.cursor(dictionary=True)
    try:
        cursor.execute("SELECT COUNT(*) AS total_assets FROM it_assets")
        assets = cursor.fetchone()

        cursor.execute("""
            SELECT status, COUNT(*) AS count
            FROM it_assets GROUP BY status
        """)
        asset_status = cursor.fetchall()

        cursor.execute("SELECT COUNT(*) AS total_incidents FROM incidents")
        incidents = cursor.fetchone()

        cursor.execute("""
            SELECT status, COUNT(*) AS count
            FROM incidents GROUP BY status
        """)
        incident_status = cursor.fetchall()

        return jsonify({
            "total_assets": assets["total_assets"],
            "asset_status": asset_status,
            "total_incidents": incidents["total_incidents"],
            "incident_status": incident_status
        }), 200
    finally:
        cursor.close()
        conn.close()

@app.get("/api/assets")
@require_auth("assets.view")
def list_assets():
    conn = get_db()
    cursor = conn.cursor(dictionary=True)
    try:
        cursor.execute("SELECT * FROM it_assets ORDER BY asset_id DESC")
        return jsonify([serialize(row) for row in cursor.fetchall()]), 200
    finally:
        cursor.close()
        conn.close()

@app.post("/api/assets")
@require_auth("assets.create")
def create_asset():
    data = request.get_json(silent=True) or {}

    required = ["asset_tag", "asset_name", "category"]
    missing = [field for field in required if not data.get(field)]
    if missing:
        return jsonify({"error": "Missing required fields", "fields": missing}), 400

    allowed = [
        "asset_tag", "asset_name", "category", "manufacturer", "model",
        "serial_number", "assigned_to", "department", "location",
        "purchase_date", "warranty_expiry", "status"
    ]

    values = [data.get(field) for field in allowed]
    columns = ", ".join(allowed)
    placeholders = ", ".join(["%s"] * len(allowed))

    conn = get_db()
    cursor = conn.cursor()
    try:
        cursor.execute(
            f"INSERT INTO it_assets ({columns}) VALUES ({placeholders})",
            values
        )
        asset_id = cursor.lastrowid
        audit(cursor, data.get("actor", "system"), "CREATE",
              "asset", asset_id, f"Created asset {data['asset_tag']}")
        conn.commit()
        return jsonify({"message": "Asset created", "asset_id": asset_id}), 201
    except Error as exc:
        conn.rollback()
        return jsonify({"error": str(exc)}), 400
    finally:
        cursor.close()
        conn.close()

@app.get("/api/assets/<int:asset_id>")
@require_auth("assets.view")
def get_asset(asset_id):
    conn = get_db()
    cursor = conn.cursor(dictionary=True)
    try:
        cursor.execute("SELECT * FROM it_assets WHERE asset_id=%s", (asset_id,))
        row = cursor.fetchone()
        if not row:
            return jsonify({"error": "Asset not found"}), 404
        return jsonify(serialize(row)), 200
    finally:
        cursor.close()
        conn.close()

@app.put("/api/assets/<int:asset_id>")
@require_auth("assets.update")
def update_asset(asset_id):
    data = request.get_json(silent=True) or {}
    allowed = [
        "asset_tag", "asset_name", "category", "manufacturer", "model",
        "serial_number", "assigned_to", "department", "location",
        "purchase_date", "warranty_expiry", "status"
    ]
    updates = {key: data[key] for key in allowed if key in data}

    if not updates:
        return jsonify({"error": "No valid fields supplied"}), 400

    conn = get_db()
    cursor = conn.cursor()
    try:
        cursor.execute("SELECT asset_id FROM it_assets WHERE asset_id=%s", (asset_id,))
        if not cursor.fetchone():
            return jsonify({"error": "Asset not found"}), 404

        assignments = ", ".join(f"{key}=%s" for key in updates)
        cursor.execute(
            f"UPDATE it_assets SET {assignments} WHERE asset_id=%s",
            list(updates.values()) + [asset_id]
        )
        audit(cursor, data.get("actor", "system"), "UPDATE",
              "asset", asset_id, "Updated asset fields: " + ", ".join(updates))
        conn.commit()
        return jsonify({"message": "Asset updated", "asset_id": asset_id}), 200
    except Error as exc:
        conn.rollback()
        return jsonify({"error": str(exc)}), 400
    finally:
        cursor.close()
        conn.close()

@app.delete("/api/assets/<int:asset_id>")
@require_auth("assets.delete")
def delete_asset(asset_id):
    conn = get_db()
    cursor = conn.cursor()
    try:
        cursor.execute("SELECT asset_tag FROM it_assets WHERE asset_id=%s", (asset_id,))
        row = cursor.fetchone()
        if not row:
            return jsonify({"error": "Asset not found"}), 404

        cursor.execute("DELETE FROM it_assets WHERE asset_id=%s", (asset_id,))
        audit(cursor, "system", "DELETE", "asset", asset_id,
              f"Deleted asset {row[0]}")
        conn.commit()
        return jsonify({"message": "Asset deleted", "asset_id": asset_id}), 200
    except Error as exc:
        conn.rollback()
        return jsonify({"error": str(exc)}), 400
    finally:
        cursor.close()
        conn.close()

@app.get("/api/incidents")
@require_auth("incidents.view")
def list_incidents():
    conn = get_db()
    cursor = conn.cursor(dictionary=True)
    try:
        cursor.execute("""
            SELECT i.*, a.asset_tag, a.asset_name
            FROM incidents i
            LEFT JOIN it_assets a ON i.asset_id = a.asset_id
            ORDER BY i.incident_id DESC
        """)
        return jsonify([serialize(row) for row in cursor.fetchall()]), 200
    finally:
        cursor.close()
        conn.close()

@app.post("/api/incidents")
@require_auth("incidents.create")
def create_incident():
    data = request.get_json(silent=True) or {}
    required = ["ticket_number", "title"]
    missing = [field for field in required if not data.get(field)]
    if missing:
        return jsonify({"error": "Missing required fields", "fields": missing}), 400

    conn = get_db()
    cursor = conn.cursor()
    try:
        cursor.execute("""
            INSERT INTO incidents
            (ticket_number, title, description, priority, status,
             requested_by, assigned_to, asset_id)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s)
        """, (
            data["ticket_number"], data["title"], data.get("description"),
            data.get("priority", "Medium"), data.get("status", "Open"),
            data.get("requested_by"), data.get("assigned_to"),
            data.get("asset_id")
        ))
        incident_id = cursor.lastrowid
        audit(cursor, data.get("requested_by", "system"), "CREATE",
              "incident", incident_id, f"Created ticket {data['ticket_number']}")
        conn.commit()
        return jsonify({"message": "Incident created", "incident_id": incident_id}), 201
    except Error as exc:
        conn.rollback()
        return jsonify({"error": str(exc)}), 400
    finally:
        cursor.close()
        conn.close()

@app.put("/api/incidents/<int:incident_id>/status")
@require_auth("incidents.update")
def update_incident_status(incident_id):
    data = request.get_json(silent=True) or {}
    status = data.get("status")
    valid_statuses = ["Open", "In Progress", "Resolved", "Closed"]

    if status not in valid_statuses:
        return jsonify({"error": "Invalid status", "allowed": valid_statuses}), 400

    conn = get_db()
    cursor = conn.cursor()
    try:
        cursor.execute(
            "UPDATE incidents SET status=%s WHERE incident_id=%s",
            (status, incident_id)
        )
        if cursor.rowcount == 0:
            cursor.execute(
                "SELECT incident_id FROM incidents WHERE incident_id=%s",
                (incident_id,)
            )
            if not cursor.fetchone():
                return jsonify({"error": "Incident not found"}), 404

        audit(cursor, data.get("actor", "system"), "STATUS_UPDATE",
              "incident", incident_id, f"Status changed to {status}")
        conn.commit()
        return jsonify({
            "message": "Incident status updated",
            "incident_id": incident_id,
            "status": status
        }), 200
    except Error as exc:
        conn.rollback()
        return jsonify({"error": str(exc)}), 400
    finally:
        cursor.close()
        conn.close()

@app.get("/api/audit-logs")
@require_auth("audit.view")
def list_audit_logs():
    conn = get_db()
    cursor = conn.cursor(dictionary=True)
    try:
        cursor.execute("SELECT * FROM audit_logs ORDER BY audit_id DESC LIMIT 100")
        return jsonify([serialize(row) for row in cursor.fetchall()]), 200
    finally:
        cursor.close()
        conn.close()

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000)
