import os
import secrets
from functools import wraps

from flask import Blueprint, request, jsonify, session, current_app
from werkzeug.security import generate_password_hash, check_password_hash
from mysql.connector import Error

auth_bp = Blueprint("auth", __name__, url_prefix="/api/auth")


def get_db():
    import mysql.connector
    return mysql.connector.connect(
        host=os.getenv("DB_HOST", "mysql"),
        port=int(os.getenv("DB_PORT", "3306")),
        user=os.getenv("DB_USER", "nexora_user"),
        password=os.getenv("DB_PASSWORD", ""),
        database=os.getenv("DB_NAME", "nexora_ops_db")
    )


def get_current_user():
    user_id = session.get("user_id")
    version = session.get("session_version")

    if not user_id or version is None:
        return None

    conn = get_db()
    cursor = conn.cursor(dictionary=True)
    try:
        cursor.execute("""
            SELECT u.user_id, u.username, u.email, u.full_name,
                   u.is_active, u.session_version, r.role_name
            FROM users u
            JOIN roles r ON r.role_id = u.role_id
            WHERE u.user_id = %s
        """, (user_id,))
        user = cursor.fetchone()

        if (
            not user
            or not user["is_active"]
            or user["session_version"] != version
        ):
            session.clear()
            return None

        return user
    finally:
        cursor.close()
        conn.close()


def get_permissions(user_id):
    conn = get_db()
    cursor = conn.cursor()
    try:
        cursor.execute("""
            SELECT p.permission_key
            FROM users u
            JOIN role_permissions rp ON rp.role_id = u.role_id
            JOIN permissions p ON p.permission_id = rp.permission_id
            WHERE u.user_id = %s AND u.is_active = TRUE
        """, (user_id,))
        return {row[0] for row in cursor.fetchall()}
    finally:
        cursor.close()
        conn.close()


def require_auth(permission=None):
    def decorator(func):
        @wraps(func)
        def wrapper(*args, **kwargs):
            user = get_current_user()
            if not user:
                return jsonify({"error": "Authentication required"}), 401

            if permission:
                permissions = get_permissions(user["user_id"])
                if permission not in permissions:
                    return jsonify({"error": "Permission denied"}), 403

            request.current_user = user
            return func(*args, **kwargs)
        return wrapper
    return decorator


@auth_bp.get("/csrf")
def csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    return jsonify({"csrf_token": session["csrf_token"]})


@auth_bp.post("/bootstrap")
def bootstrap_admin():
    expected_token = os.getenv("NEXORA_BOOTSTRAP_TOKEN", "")
    supplied_token = request.headers.get("X-Bootstrap-Token", "")

    if not expected_token or not secrets.compare_digest(
        supplied_token, expected_token
    ):
        return jsonify({"error": "Invalid bootstrap authorization"}), 403

    data = request.get_json(silent=True) or {}
    username = str(data.get("username", "")).strip()
    email = str(data.get("email", "")).strip().lower()
    full_name = str(data.get("full_name", "")).strip()
    password = data.get("password", "")

    if not all([username, email, full_name, password]):
        return jsonify({"error": "username, email, full_name and password are required"}), 400

    if len(username) > 80 or len(email) > 190 or len(password) < 12:
        return jsonify({"error": "Invalid username/email length or password too short (minimum 12 characters)"}), 400

    conn = get_db()
    cursor = conn.cursor()
    try:
        cursor.execute("SELECT COUNT(*) FROM users")
        if cursor.fetchone()[0] != 0:
            return jsonify({"error": "Bootstrap is already completed"}), 409

        cursor.execute("SELECT role_id FROM roles WHERE role_name='Admin'")
        role = cursor.fetchone()
        if not role:
            return jsonify({"error": "Admin role is not configured"}), 500

        cursor.execute("""
            INSERT INTO users
                (username, email, password_hash, full_name, role_id)
            VALUES (%s, %s, %s, %s, %s)
        """, (
            username, email, generate_password_hash(password),
            full_name, role[0]
        ))
        user_id = cursor.lastrowid

        cursor.execute("""
            INSERT INTO audit_logs
                (actor, action, entity_type, entity_id, details)
            VALUES (%s, 'BOOTSTRAP', 'user', %s, 'Initial administrator created')
        """, (username, user_id))

        conn.commit()
        return jsonify({"message": "Initial administrator created"}), 201
    except Error:
        conn.rollback()
        current_app.logger.exception("Admin bootstrap failed")
        return jsonify({"error": "Unable to create administrator"}), 500
    finally:
        cursor.close()
        conn.close()


@auth_bp.post("/login")
def login():
    data = request.get_json(silent=True) or {}
    username = str(data.get("username", "")).strip()
    password = data.get("password", "")

    if not username or not password:
        return jsonify({"error": "Username and password are required"}), 400

    conn = get_db()
    cursor = conn.cursor(dictionary=True)
    try:
        cursor.execute("""
            SELECT u.user_id, u.username, u.email, u.full_name,
                   u.password_hash, u.is_active, u.session_version,
                   r.role_name
            FROM users u
            JOIN roles r ON r.role_id = u.role_id
            WHERE u.username = %s OR u.email = %s
            LIMIT 1
        """, (username, username))
        user = cursor.fetchone()

        if (
            not user
            or not user["is_active"]
            or not check_password_hash(user["password_hash"], password)
        ):
            return jsonify({"error": "Invalid username or password"}), 401

        session.clear()
        session["user_id"] = user["user_id"]
        session["session_version"] = user["session_version"]
        session["csrf_token"] = secrets.token_urlsafe(32)

        cursor.execute(
            "UPDATE users SET last_login_at=CURRENT_TIMESTAMP WHERE user_id=%s",
            (user["user_id"],)
        )
        cursor.execute("""
            INSERT INTO audit_logs
                (actor, action, entity_type, entity_id, details)
            VALUES (%s, 'LOGIN', 'user', %s, 'Successful login')
        """, (user["username"], user["user_id"]))
        conn.commit()

        return jsonify({
            "message": "Login successful",
            "user": {
                "user_id": user["user_id"],
                "username": user["username"],
                "full_name": user["full_name"],
                "email": user["email"],
                "role": user["role_name"]
            },
            "csrf_token": session["csrf_token"]
        })
    except Error:
        conn.rollback()
        current_app.logger.exception("Login database error")
        return jsonify({"error": "Login service unavailable"}), 503
    finally:
        cursor.close()
        conn.close()


@auth_bp.post("/logout")
def logout():
    user = get_current_user()
    if user:
        conn = get_db()
        cursor = conn.cursor()
        try:
            cursor.execute("""
                INSERT INTO audit_logs
                    (actor, action, entity_type, entity_id, details)
                VALUES (%s, 'LOGOUT', 'user', %s, 'User logged out')
            """, (user["username"], user["user_id"]))
            conn.commit()
        finally:
            cursor.close()
            conn.close()

    session.clear()
    return jsonify({"message": "Logout successful"})


@auth_bp.get("/me")
def me():
    user = get_current_user()
    if not user:
        return jsonify({"error": "Authentication required"}), 401

    permissions = sorted(get_permissions(user["user_id"]))
    return jsonify({
        "user": {
            "user_id": user["user_id"],
            "username": user["username"],
            "email": user["email"],
            "full_name": user["full_name"],
            "role": user["role_name"]
        },
        "permissions": permissions
    })


@auth_bp.get("/roles")
def list_roles():
    user = get_current_user()
    if not user:
        return jsonify({"error": "Authentication required"}), 401

    permissions = get_permissions(user["user_id"])
    if "roles.view" not in permissions:
        return jsonify({"error": "Permission denied"}), 403

    conn = get_db()
    cursor = conn.cursor(dictionary=True)
    try:
        cursor.execute("""
            SELECT r.role_id, r.role_name, r.description,
                   COUNT(rp.permission_id) AS permission_count
            FROM roles r
            LEFT JOIN role_permissions rp ON rp.role_id = r.role_id
            GROUP BY r.role_id, r.role_name, r.description
            ORDER BY r.role_id
        """)
        return jsonify(cursor.fetchall())
    finally:
        cursor.close()
        conn.close()


@auth_bp.get("/users")
def list_users():
    user = get_current_user()
    if not user:
        return jsonify({"error": "Authentication required"}), 401

    permissions = get_permissions(user["user_id"])
    if "users.view" not in permissions:
        return jsonify({"error": "Permission denied"}), 403

    conn = get_db()
    cursor = conn.cursor(dictionary=True)
    try:
        cursor.execute("""
            SELECT u.user_id, u.username, u.email, u.full_name,
                   u.is_active, u.last_login_at, u.created_at, r.role_name
            FROM users u JOIN roles r ON r.role_id = u.role_id
            ORDER BY u.user_id DESC
        """)
        return jsonify(cursor.fetchall())
    finally:
        cursor.close()
        conn.close()


@auth_bp.post("/users")
def create_user():
    user = get_current_user()
    if not user:
        return jsonify({"error": "Authentication required"}), 401

    if "users.create" not in get_permissions(user["user_id"]):
        return jsonify({"error": "Permission denied"}), 403

    data = request.get_json(silent=True) or {}
    username = str(data.get("username", "")).strip()
    email = str(data.get("email", "")).strip().lower()
    full_name = str(data.get("full_name", "")).strip()
    password = data.get("password", "")
    role_id = data.get("role_id")

    if not all([username, email, full_name, password, role_id]):
        return jsonify({"error": "All user fields are required"}), 400
    if len(password) < 12:
        return jsonify({"error": "Password must contain at least 12 characters"}), 400

    conn = get_db()
    cursor = conn.cursor()
    try:
        cursor.execute("""
            INSERT INTO users (username, email, password_hash, full_name, role_id)
            VALUES (%s, %s, %s, %s, %s)
        """, (
            username, email, generate_password_hash(password),
            full_name, role_id
        ))
        new_id = cursor.lastrowid
        cursor.execute("""
            INSERT INTO audit_logs
                (actor, action, entity_type, entity_id, details)
            VALUES (%s, 'CREATE', 'user', %s, 'User account created')
        """, (user["username"], new_id))
        conn.commit()
        return jsonify({"message": "User created", "user_id": new_id}), 201
    except Error:
        conn.rollback()
        return jsonify({"error": "Unable to create user; check username, email and role"}), 400
    finally:
        cursor.close()
        conn.close()


@auth_bp.patch("/users/<int:user_id>/deactivate")
def deactivate_user(user_id):
    actor = get_current_user()
    if not actor:
        return jsonify({"error": "Authentication required"}), 401

    if "users.deactivate" not in get_permissions(actor["user_id"]):
        return jsonify({"error": "Permission denied"}), 403

    if user_id == actor["user_id"]:
        return jsonify({"error": "You cannot deactivate your own account"}), 400

    conn = get_db()
    cursor = conn.cursor()
    try:
        cursor.execute("""
            UPDATE users
            SET is_active=FALSE, session_version=session_version+1
            WHERE user_id=%s AND is_active=TRUE
        """, (user_id,))
        if cursor.rowcount == 0:
            return jsonify({"error": "Active user not found"}), 404

        cursor.execute("""
            INSERT INTO audit_logs
                (actor, action, entity_type, entity_id, details)
            VALUES (%s, 'DEACTIVATE', 'user', %s, 'User deactivated')
        """, (actor["username"], user_id))
        conn.commit()
        return jsonify({"message": "User deactivated"})
    except Error:
        conn.rollback()
        current_app.logger.exception("User deactivation failed")
        return jsonify({"error": "Unable to deactivate user"}), 500
    finally:
        cursor.close()
        conn.close()
