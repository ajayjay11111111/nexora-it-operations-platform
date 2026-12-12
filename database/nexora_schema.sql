CREATE DATABASE IF NOT EXISTS nexora_ops_db;

USE nexora_ops_db;

CREATE TABLE IF NOT EXISTS it_assets (
    asset_id INT AUTO_INCREMENT PRIMARY KEY,
    asset_tag VARCHAR(50) NOT NULL UNIQUE,
    asset_name VARCHAR(150) NOT NULL,
    category ENUM('Laptop','Desktop','Server','Network','Storage','Other') NOT NULL,
    manufacturer VARCHAR(100),
    model VARCHAR(100),
    serial_number VARCHAR(100),
    assigned_to VARCHAR(150),
    department VARCHAR(100),
    location VARCHAR(150),
    purchase_date DATE,
    warranty_expiry DATE,
    status ENUM('Available','Assigned','In Repair','Retired') DEFAULT 'Available',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS incidents (
    incident_id INT AUTO_INCREMENT PRIMARY KEY,
    ticket_number VARCHAR(50) NOT NULL UNIQUE,
    title VARCHAR(200) NOT NULL,
    description TEXT,
    priority ENUM('Low','Medium','High','Critical') DEFAULT 'Medium',
    status ENUM('Open','In Progress','Resolved','Closed') DEFAULT 'Open',
    requested_by VARCHAR(150),
    assigned_to VARCHAR(150),
    asset_id INT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    CONSTRAINT fk_incident_asset
        FOREIGN KEY (asset_id) REFERENCES it_assets(asset_id)
        ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS audit_logs (
    audit_id BIGINT AUTO_INCREMENT PRIMARY KEY,
    actor VARCHAR(150),
    action VARCHAR(100) NOT NULL,
    entity_type VARCHAR(50) NOT NULL,
    entity_id INT,
    details TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX idx_assets_status ON it_assets(status);
CREATE INDEX idx_assets_category ON it_assets(category);
CREATE INDEX idx_incidents_status ON incidents(status);
CREATE INDEX idx_incidents_priority ON incidents(priority);

-- =========================================================
-- NEXORA PHASE 1: USER LOGIN AND ROLE-BASED ACCESS CONTROL
-- Additive schema: existing tables are not modified.
-- =========================================================

CREATE TABLE IF NOT EXISTS roles (
    role_id INT AUTO_INCREMENT PRIMARY KEY,
    role_name VARCHAR(50) NOT NULL UNIQUE,
    description VARCHAR(255),
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS permissions (
    permission_id INT AUTO_INCREMENT PRIMARY KEY,
    permission_key VARCHAR(100) NOT NULL UNIQUE,
    description VARCHAR(255)
);

CREATE TABLE IF NOT EXISTS role_permissions (
    role_id INT NOT NULL,
    permission_id INT NOT NULL,
    PRIMARY KEY (role_id, permission_id),
    CONSTRAINT fk_rp_role FOREIGN KEY (role_id)
        REFERENCES roles(role_id) ON DELETE CASCADE,
    CONSTRAINT fk_rp_permission FOREIGN KEY (permission_id)
        REFERENCES permissions(permission_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS users (
    user_id BIGINT AUTO_INCREMENT PRIMARY KEY,
    username VARCHAR(80) NOT NULL UNIQUE,
    email VARCHAR(190) NOT NULL UNIQUE,
    password_hash VARCHAR(255) NOT NULL,
    full_name VARCHAR(150) NOT NULL,
    role_id INT NOT NULL,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    session_version INT NOT NULL DEFAULT 1,
    last_login_at TIMESTAMP NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        ON UPDATE CURRENT_TIMESTAMP,
    CONSTRAINT fk_users_role FOREIGN KEY (role_id)
        REFERENCES roles(role_id)
);

INSERT IGNORE INTO roles (role_name, description) VALUES
('Admin', 'Full platform administration'),
('IT Manager', 'IT operations and service management'),
('Engineer', 'Technical operations and incident resolution'),
('Service Desk', 'Service desk and incident handling'),
('Read-only', 'Read-only platform access');

INSERT IGNORE INTO permissions (permission_key, description) VALUES
('dashboard.view', 'View dashboard'),
('assets.view', 'View IT assets'),
('assets.create', 'Create IT assets'),
('assets.update', 'Update IT assets'),
('assets.delete', 'Delete IT assets'),
('incidents.view', 'View incidents'),
('incidents.create', 'Create incidents'),
('incidents.update', 'Update incident status'),
('audit.view', 'View audit logs'),
('users.view', 'View users'),
('users.create', 'Create users'),
('users.update', 'Update users'),
('users.deactivate', 'Deactivate users'),
('roles.view', 'View roles and permissions'),
('roles.manage', 'Manage role permissions');

-- Admin: all permissions
INSERT IGNORE INTO role_permissions (role_id, permission_id)
SELECT r.role_id, p.permission_id
FROM roles r CROSS JOIN permissions p
WHERE r.role_name = 'Admin';

-- IT Manager: asset, incident, dashboard and audit operations
INSERT IGNORE INTO role_permissions (role_id, permission_id)
SELECT r.role_id, p.permission_id
FROM roles r JOIN permissions p
WHERE r.role_name = 'IT Manager'
AND p.permission_key IN (
    'dashboard.view','assets.view','assets.create','assets.update',
    'assets.delete','incidents.view','incidents.create',
    'incidents.update','audit.view'
);

-- Engineer: technical asset and incident operations
INSERT IGNORE INTO role_permissions (role_id, permission_id)
SELECT r.role_id, p.permission_id
FROM roles r JOIN permissions p
WHERE r.role_name = 'Engineer'
AND p.permission_key IN (
    'dashboard.view','assets.view','incidents.view',
    'incidents.update'
);

-- Service Desk: dashboard, view assets and incident handling
INSERT IGNORE INTO role_permissions (role_id, permission_id)
SELECT r.role_id, p.permission_id
FROM roles r JOIN permissions p
WHERE r.role_name = 'Service Desk'
AND p.permission_key IN (
    'dashboard.view','assets.view','incidents.view',
    'incidents.create'
);

-- Read-only: view access only
INSERT IGNORE INTO role_permissions (role_id, permission_id)
SELECT r.role_id, p.permission_id
FROM roles r JOIN permissions p
WHERE r.role_name = 'Read-only'
AND p.permission_key IN (
    'dashboard.view','assets.view','incidents.view'
);
