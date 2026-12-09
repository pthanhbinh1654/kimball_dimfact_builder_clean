-- Dimfact V2.1-A Real-World Messy Enterprise Database (PostgreSQL 15)
-- Intentionally replicates painful production DB quirks:
--   1. Zero FOREIGN KEY constraints
--   2. Mixed-case Vietnamese/English column names (MaNhanVien, sUKIENId, NgayCapNhat)
--   3. Duplicate business keys requiring Dedup by latest timestamp
--   4. Soft-delete columns (deleted_at)
--   5. Composite primary keys (order_code + line_no)
--   6. Polymorphic table (activity_logs: className + classPK -> users / projects)
--   7. Orphan foreign keys (user_id = 9999 not in users) requiring Unknown Member '-1'

CREATE SCHEMA IF NOT EXISTS messy_erp;

DROP TABLE IF EXISTS messy_erp.activity_logs;
DROP TABLE IF EXISTS messy_erp.invoice_lines;
DROP TABLE IF EXISTS messy_erp.projects;
DROP TABLE IF EXISTS messy_erp.users;

CREATE TABLE messy_erp.users (
    "userId" INTEGER NOT NULL,
    "FullName" VARCHAR(120) NOT NULL,
    "DepartmentCode" VARCHAR(40),
    "updatedAt" TIMESTAMP NOT NULL,
    deleted_at TIMESTAMP
);

-- Intentional duplicate userId=1 (older + newer) and soft-deleted userId=3
INSERT INTO messy_erp.users ("userId", "FullName", "DepartmentCode", "updatedAt", deleted_at) VALUES
    (1, 'Nguyen Van An (Old)', 'SALES', '2025-01-01 08:00:00', NULL),
    (1, 'Nguyen Van An', 'FINANCE', '2025-02-10 09:30:00', NULL),
    (2, 'Tran Thi Binh', 'TECH', '2025-02-05 10:00:00', NULL),
    (3, 'Le Minh Cuong', 'OPS', '2025-02-08 11:00:00', '2025-03-01 12:00:00');

CREATE TABLE messy_erp.projects (
    "projectId" INTEGER NOT NULL,
    "ProjectName" VARCHAR(150) NOT NULL,
    "Region" VARCHAR(50),
    "updatedAt" TIMESTAMP NOT NULL
);

INSERT INTO messy_erp.projects ("projectId", "ProjectName", "Region", "updatedAt") VALUES
    (10, 'ERP Migration', 'North', '2025-01-15 09:00:00'),
    (20, 'Data Warehouse V2', 'South', '2025-02-20 14:00:00');

-- Composite grain (invoice_code, line_no) + orphan userId=9999 + duplicate row
CREATE TABLE messy_erp.invoice_lines (
    invoice_code VARCHAR(30) NOT NULL,
    line_no INTEGER NOT NULL,
    "userId" INTEGER NOT NULL,
    "projectId" INTEGER NOT NULL,
    amount NUMERIC(12, 2) NOT NULL,
    qty INTEGER NOT NULL,
    "NgayLap" DATE NOT NULL,
    "updatedAt" TIMESTAMP NOT NULL
);

INSERT INTO messy_erp.invoice_lines (invoice_code, line_no, "userId", "projectId", amount, qty, "NgayLap", "updatedAt") VALUES
    ('INV-001', 1, 1, 10, 500.00, 2, '2025-02-11', '2025-02-11 08:00:00'),
    ('INV-001', 1, 1, 10, 550.00, 2, '2025-02-11', '2025-02-12 09:00:00'),
    ('INV-001', 2, 2, 20, 1200.00, 1, '2025-02-15', '2025-02-15 10:00:00'),
    ('INV-002', 1, 9999, 20, 300.00, 3, '2025-02-18', '2025-02-18 11:00:00'),
    ('INV-003', 1, 3, 10, 750.00, 5, '2025-03-02', '2025-03-02 15:00:00');

-- Polymorphic reference table (className + classPK points to BOTH users AND projects!)
CREATE TABLE messy_erp.activity_logs (
    log_id INTEGER NOT NULL,
    "className" VARCHAR(50) NOT NULL,
    "classPK" INTEGER NOT NULL,
    "ActionName" VARCHAR(60) NOT NULL,
    duration_sec INTEGER NOT NULL,
    created_at TIMESTAMP NOT NULL
);

INSERT INTO messy_erp.activity_logs (log_id, "className", "classPK", "ActionName", duration_sec, created_at) VALUES
    (901, 'User', 1, 'LOGIN', 12, '2025-02-11 08:05:00'),
    (902, 'User', 2, 'EXPORT', 45, '2025-02-15 10:30:00'),
    (903, 'Project', 10, 'DEPLOY', 180, '2025-02-16 14:00:00'),
    (904, 'Project', 20, 'APPROVE', 30, '2025-02-21 16:20:00'),
    (905, 'User', 9999, 'AUDIT', 10, '2025-02-22 09:00:00');
