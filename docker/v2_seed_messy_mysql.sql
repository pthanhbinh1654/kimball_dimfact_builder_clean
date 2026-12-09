-- Dimfact V2.1-A Real-World Messy Enterprise Database (MySQL 8.0)
-- Intentionally replicates painful production DB quirks:
--   Zero FK constraints, duplicates, soft deletes, composite keys, polymorphic refs, orphan FKs.

CREATE DATABASE IF NOT EXISTS messy_erp;
GRANT ALL PRIVILEGES ON messy_erp.* TO 'dimfact_v2'@'%';
FLUSH PRIVILEGES;

USE messy_erp;

DROP TABLE IF EXISTS activity_logs;
DROP TABLE IF EXISTS invoice_lines;
DROP TABLE IF EXISTS projects;
DROP TABLE IF EXISTS users;

CREATE TABLE users (
    userId INT NOT NULL,
    FullName VARCHAR(120) NOT NULL,
    DepartmentCode VARCHAR(40),
    updatedAt DATETIME NOT NULL,
    deleted_at DATETIME
);

INSERT INTO users (userId, FullName, DepartmentCode, updatedAt, deleted_at) VALUES
    (1, 'Nguyen Van An (Old)', 'SALES', '2025-01-01 08:00:00', NULL),
    (1, 'Nguyen Van An', 'FINANCE', '2025-02-10 09:30:00', NULL),
    (2, 'Tran Thi Binh', 'TECH', '2025-02-05 10:00:00', NULL),
    (3, 'Le Minh Cuong', 'OPS', '2025-02-08 11:00:00', '2025-03-01 12:00:00');

CREATE TABLE projects (
    projectId INT NOT NULL,
    ProjectName VARCHAR(150) NOT NULL,
    Region VARCHAR(50),
    updatedAt DATETIME NOT NULL
);

INSERT INTO projects (projectId, ProjectName, Region, updatedAt) VALUES
    (10, 'ERP Migration', 'North', '2025-01-15 09:00:00'),
    (20, 'Data Warehouse V2', 'South', '2025-02-20 14:00:00');

CREATE TABLE invoice_lines (
    invoice_code VARCHAR(30) NOT NULL,
    line_no INT NOT NULL,
    userId INT NOT NULL,
    projectId INT NOT NULL,
    amount DECIMAL(12, 2) NOT NULL,
    qty INT NOT NULL,
    NgayLap DATE NOT NULL,
    updatedAt DATETIME NOT NULL
);

INSERT INTO invoice_lines (invoice_code, line_no, userId, projectId, amount, qty, NgayLap, updatedAt) VALUES
    ('INV-001', 1, 1, 10, 500.00, 2, '2025-02-11', '2025-02-11 08:00:00'),
    ('INV-001', 1, 1, 10, 550.00, 2, '2025-02-11', '2025-02-12 09:00:00'),
    ('INV-001', 2, 2, 20, 1200.00, 1, '2025-02-15', '2025-02-15 10:00:00'),
    ('INV-002', 1, 9999, 20, 300.00, 3, '2025-02-18', '2025-02-18 11:00:00'),
    ('INV-003', 1, 3, 10, 750.00, 5, '2025-03-02', '2025-03-02 15:00:00');

CREATE TABLE activity_logs (
    log_id INT NOT NULL,
    className VARCHAR(50) NOT NULL,
    classPK INT NOT NULL,
    ActionName VARCHAR(60) NOT NULL,
    duration_sec INT NOT NULL,
    created_at DATETIME NOT NULL
);

INSERT INTO activity_logs (log_id, className, classPK, ActionName, duration_sec, created_at) VALUES
    (901, 'User', 1, 'LOGIN', 12, '2025-02-11 08:05:00'),
    (902, 'User', 2, 'EXPORT', 45, '2025-02-15 10:30:00'),
    (903, 'Project', 10, 'DEPLOY', 180, '2025-02-16 14:00:00'),
    (904, 'Project', 20, 'APPROVE', 30, '2025-02-21 16:20:00'),
    (905, 'User', 9999, 'AUDIT', 10, '2025-02-22 09:00:00');
