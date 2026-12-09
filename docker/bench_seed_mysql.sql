-- ============================================================================
-- Dimfact Enterprise Benchmark DB (MySQL 8.0) — Database: enterprise_bench
-- Mirrors all 15 real-world DW & messy RDBMS patterns across 16 coherent tables.
-- ============================================================================

CREATE DATABASE IF NOT EXISTS enterprise_bench CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
GRANT ALL PRIVILEGES ON enterprise_bench.* TO 'dimfact_v2'@'%';
FLUSH PRIVILEGES;

USE enterprise_bench;

DROP TABLE IF EXISTS daily_account_balances;
DROP TABLE IF EXISTS cdc_inventory_moves;
DROP TABLE IF EXISTS marketing_flags;
DROP TABLE IF EXISTS fx_rates;
DROP TABLE IF EXISTS course_attendance;
DROP TABLE IF EXISTS payments_ewallet;
DROP TABLE IF EXISTS payments_bank;
DROP TABLE IF EXISTS ticket_assignees;
DROP TABLE IF EXISTS support_tickets;
DROP TABLE IF EXISTS audit_events;
DROP TABLE IF EXISTS shipments;
DROP TABLE IF EXISTS contract_lines;
DROP TABLE IF EXISTS customers;
DROP TABLE IF EXISTS employees;
DROP TABLE IF EXISTS org_departments;
DROP TABLE IF EXISTS org_branches;
DROP TABLE IF EXISTS org_regions;

CREATE TABLE org_regions (
    region_id INT PRIMARY KEY,
    RegionName VARCHAR(80) NOT NULL,
    country_code VARCHAR(10) NOT NULL
);

CREATE TABLE org_branches (
    branch_id INT PRIMARY KEY,
    region_id INT NOT NULL,
    BranchName VARCHAR(100) NOT NULL,
    city VARCHAR(80) NOT NULL
);

CREATE TABLE org_departments (
    dept_id INT PRIMARY KEY,
    branch_id INT NOT NULL,
    DeptName VARCHAR(100) NOT NULL,
    cost_center VARCHAR(30) NOT NULL
);

CREATE TABLE employees (
    emp_id INT NOT NULL,
    EmpCode VARCHAR(30) NOT NULL,
    FullName VARCHAR(120) NOT NULL,
    manager_id INT NULL,
    dept_id INT NULL,
    job_title VARCHAR(80) NOT NULL,
    updated_at DATETIME NOT NULL,
    deleted_at DATETIME NULL
);

CREATE TABLE customers (
    customer_id BIGINT NOT NULL,
    TenKhachHang VARCHAR(160) NOT NULL,
    tier VARCHAR(30) NOT NULL,
    city VARCHAR(80) NOT NULL,
    email VARCHAR(150) NULL,
    updated_at DATETIME NOT NULL,
    deleted_at DATETIME NULL
);

CREATE TABLE contract_lines (
    MaHopDong VARCHAR(40) NOT NULL,
    line_seq INT NOT NULL,
    customer_id BIGINT NULL,
    product_code VARCHAR(40) NOT NULL,
    branch_id INT NOT NULL,
    unit_price DECIMAL(18, 4) NOT NULL,
    qty INT NOT NULL,
    discount_pct DECIMAL(5, 2) NOT NULL DEFAULT 0,
    currency_code VARCHAR(10) NOT NULL,
    created_date DATE NOT NULL,
    updated_at DATETIME NOT NULL
);

CREATE TABLE shipments (
    shipment_id INT PRIMARY KEY,
    contract_code VARCHAR(40) NOT NULL,
    sender_branch_id INT NOT NULL,
    receiver_branch_id INT NOT NULL,
    order_date DATE NOT NULL,
    ship_date DATE NULL,
    delivery_date DATE NULL,
    status VARCHAR(30) NOT NULL,
    shipping_cost DECIMAL(12, 2) NOT NULL,
    updated_at DATETIME NOT NULL
);

CREATE TABLE audit_events (
    event_id BIGINT PRIMARY KEY,
    entity_type VARCHAR(40) NOT NULL,
    entity_id BIGINT NOT NULL,
    actor_emp_id INT NULL,
    action_code VARCHAR(50) NOT NULL,
    duration_ms INT NOT NULL,
    payload_json JSON NULL,
    event_ts DATETIME NOT NULL
);

CREATE TABLE support_tickets (
    ticket_id INT PRIMARY KEY,
    customer_id BIGINT NOT NULL,
    priority VARCHAR(20) NOT NULL,
    resolution_hours DECIMAL(8, 2) NOT NULL,
    opened_date DATE NOT NULL
);

CREATE TABLE ticket_assignees (
    ticket_id INT NOT NULL,
    emp_id INT NOT NULL,
    allocation_weight DECIMAL(5, 2) NOT NULL,
    assigned_at DATETIME NOT NULL
);

CREATE TABLE payments_bank (
    bank_txn_id VARCHAR(40) PRIMARY KEY,
    contract_code VARCHAR(40) NOT NULL,
    customer_id BIGINT NOT NULL,
    paid_amount DECIMAL(18, 2) NOT NULL,
    paid_at DATETIME NOT NULL
);

CREATE TABLE payments_ewallet (
    wallet_txn_id VARCHAR(40) PRIMARY KEY,
    contract_ref VARCHAR(40) NOT NULL,
    customer_id BIGINT NOT NULL,
    amount_vnd DECIMAL(18, 2) NOT NULL,
    txn_time DATETIME NOT NULL
);

CREATE TABLE course_attendance (
    attendance_id INT PRIMARY KEY,
    emp_id INT NOT NULL,
    course_code VARCHAR(30) NOT NULL,
    branch_id INT NOT NULL,
    attend_date DATE NOT NULL,
    is_present TINYINT(1) NOT NULL
);

CREATE TABLE fx_rates (
    rate_date DATE NOT NULL,
    currency_code VARCHAR(10) NOT NULL,
    vnd_rate DECIMAL(14, 4) NOT NULL
);

CREATE TABLE daily_account_balances (
    balance_date DATE NOT NULL,
    customer_id BIGINT NOT NULL,
    branch_id INT NOT NULL,
    ending_balance DECIMAL(18, 2) NOT NULL,
    credit_limit DECIMAL(18, 2) NOT NULL
);

CREATE TABLE cdc_inventory_moves (
    move_id INT NOT NULL,
    branch_id INT NOT NULL,
    sku VARCHAR(40) NOT NULL,
    delta_qty INT NOT NULL,
    _ab_cdc_log_file VARCHAR(40) NOT NULL,
    _ab_cdc_log_pos BIGINT NOT NULL,
    _ab_cdc_updated_at DATETIME NOT NULL,
    _ab_cdc_deleted_at DATETIME NULL
);

CREATE TABLE marketing_flags (
    flag_id INT PRIMARY KEY,
    campaign_code VARCHAR(30) NOT NULL,
    channel VARCHAR(30) NOT NULL,
    is_vip_offer TINYINT(1) NOT NULL,
    is_auto_renew TINYINT(1) NOT NULL,
    risk_flag VARCHAR(20) NOT NULL
);

INSERT INTO org_regions VALUES (1, 'Mien Bac', 'VN'), (2, 'Mien Nam', 'VN');
INSERT INTO org_branches VALUES (10, 1, 'Chi nhanh Ha Noi', 'Ha Noi'), (20, 2, 'Chi nhanh TP.HCM', 'Ho Chi Minh'), (30, 2, 'Chi nhanh Can Tho', 'Can Tho');
INSERT INTO org_departments VALUES (100, 10, 'Kinh doanh Doanh nghiep', 'CC-HN-01'), (200, 20, 'Van hanh & Giao nhan', 'CC-HCM-02'), (300, 20, 'Cham soc Khach hang', 'CC-HCM-03');

INSERT INTO employees VALUES
    (1, 'EMP-001', 'Tran Minh Quan', NULL, 100, 'CEO', '2025-01-01 08:00:00', NULL),
    (2, 'EMP-002', 'Nguyen Thi Lan', 1, 100, 'Sales Lead', '2025-01-05 08:00:00', NULL),
    (2, 'EMP-002', 'Nguyen Thi Lan', 1, 100, 'Sales Director', '2025-02-10 09:00:00', NULL),
    (3, 'EMP-003', 'Le Hoang Phuc', 2, 200, 'Account Exec', '2025-01-15 10:00:00', NULL),
    (4, 'EMP-004', 'Pham Thu Trang', 1, 300, 'CS Specialist', '2025-01-20 11:00:00', NULL),
    (5, 'EMP-005', 'Vo Quoc Dat', 2, 200, 'Former Staff', '2025-02-01 12:00:00', '2025-02-28 17:00:00');

INSERT INTO customers VALUES
    (1001, '  Công ty TNHH Ánh Dương — Hà Nội  ', 'Silver', 'Ha Noi', 'contact@anhduong.vn', '2025-01-10 08:00:00', NULL),
    (1002, 'O''Brien & Co. Logistics', 'Gold', 'Ho Chi Minh', NULL, '2025-01-12 09:30:00', NULL),
    (1003, 'Tập đoàn Sao Việt', 'Enterprise', 'Ho Chi Minh', '', '2025-01-15 10:00:00', NULL),
    (9007199254740993, 'BigInt Corp Global', 'Silver', 'Can Tho', 'big@global.io', '2025-01-20 11:00:00', NULL);

INSERT INTO contract_lines VALUES
    ('HD-2025-01', 1, 1001, 'SKU-ERP', 10, 1200.5000, 2, 5.00, 'USD', '2025-01-15', '2025-01-15 09:00:00'),
    ('HD-2025-01', 1, 1001, 'SKU-ERP', 10, 1250.7500, 2, 5.00, 'USD', '2025-01-15', '2025-01-16 14:00:00'),
    ('HD-2025-01', 2, 1001, 'SKU-SUP', 10, 5000000.0000, 1, 0.00, 'VND', '2025-01-15', '2025-01-15 09:05:00'),
    ('HD-2025-02', 1, 1002, 'SKU-ERP', 20, 1200.0000, -1, 0.00, 'USD', '2025-02-01', '2025-02-01 10:00:00'),
    ('HD-2025-03', 1, 99999, 'SKU-CLD', 20, 800.2500, 3, 10.00, 'EUR', '2025-02-10', '2025-02-10 11:00:00'),
    ('HD-2025-04', 1, NULL, 'SKU-CLD', 30, 0.0000, 1, 0.00, 'VND', '2025-02-12', '2025-02-12 12:00:00'),
    ('HD-2025-05', 1, 9007199254740993, 'SKU-ERP', 30, 999.9999, 4, 2.50, 'USD', '2025-02-15', '2025-02-15 15:00:00');

INSERT INTO shipments VALUES
    (7001, 'HD-2025-01', 10, 20, '2025-01-15', '2025-01-16', '2025-01-18', 'delivered', 350000.00, '2025-01-18 16:00:00'),
    (7002, 'HD-2025-02', 20, 30, '2025-02-01', '2025-02-02', NULL, 'in_transit', 220000.00, '2025-02-02 09:00:00'),
    (7003, 'HD-2025-03', 10, 888, '2025-02-10', NULL, NULL, 'pending', 180000.00, '2025-02-10 12:00:00');

INSERT INTO audit_events VALUES
    (8001, 'Customer', 1001, 2, 'UPDATE_TIER', 45, '{"source":"web","old":"Bronze","new":"Silver"}', '2025-01-10 08:05:00'),
    (8002, 'Employee', 3, 1, 'APPROVE_DEAL', 120, '{"source":"mobile","amount":2500}', '2025-01-16 14:10:00'),
    (8003, 'Branch', 20, 4, 'STOCK_AUDIT', 310, '{"nested":{"ok":true,"tags":["q1","hcm"]}}', '2025-02-05 10:00:00'),
    (8004, 'Customer', 99999, 2, 'SYNC_RETRY', 15, NULL, '2025-02-10 11:05:00');

INSERT INTO support_tickets VALUES (301, 1001, 'high', 6.50, '2025-01-20'), (302, 1002, 'medium', 12.00, '2025-02-04');
INSERT INTO ticket_assignees VALUES (301, 3, 0.60, '2025-01-20 09:00:00'), (301, 4, 0.40, '2025-01-20 09:30:00'), (302, 4, 1.00, '2025-02-04 10:00:00');
INSERT INTO payments_bank VALUES ('BNK-01', 'HD-2025-01', 1001, 60000000.00, '2025-01-17 10:00:00'), ('BNK-02', 'HD-2025-05', 9007199254740993, 95000000.00, '2025-02-16 11:00:00');
INSERT INTO payments_ewallet VALUES ('EWL-01', 'HD-2025-01', 1001, 5000000.00, '2025-01-17 10:30:00'), ('EWL-02', 'HD-2025-03', 99999, 12000000.00, '2025-02-11 08:15:00');
INSERT INTO course_attendance VALUES (401, 2, 'SQL-101', 10, '2025-01-25', 1), (402, 3, 'SQL-101', 20, '2025-01-25', 1), (403, 4, 'DBT-201', 20, '2025-02-08', 0);
INSERT INTO fx_rates VALUES ('2025-01-15', 'VND', 1.0000), ('2025-01-15', 'USD', 25300.0000), ('2025-02-01', 'USD', 25450.0000), ('2025-02-10', 'EUR', 27100.5000), ('2025-02-12', 'VND', 1.0000), ('2025-02-15', 'USD', 25500.0000);
INSERT INTO daily_account_balances VALUES ('2025-01-31', 1001, 10, 150000000.00, 300000000.00), ('2025-02-28', 1001, 10, 180000000.00, 300000000.00), ('2025-01-31', 1002, 20, 85000000.00, 200000000.00), ('2025-02-28', 1002, 20, 62000000.00, 200000000.00);
INSERT INTO cdc_inventory_moves VALUES
    (601, 10, 'SKU-ERP', 10, 'mysql-bin.000001', 100, '2025-01-15 09:00:00', NULL),
    (601, 10, 'SKU-ERP', 12, 'mysql-bin.000001', 250, '2025-01-15 09:00:00', NULL),
    (602, 20, 'SKU-CLD', 5,  'mysql-bin.000001', 300, '2025-01-16 10:00:00', NULL),
    (602, 20, 'SKU-CLD', 5,  'mysql-bin.000001', 420, '2025-01-16 10:05:00', '2025-01-16 10:05:00'),
    (603, 30, 'SKU-SUP', -2, 'mysql-bin.000002', 50,  '2025-02-01 08:00:00', NULL);
INSERT INTO marketing_flags VALUES (1, 'TET-2025', 'online', 1, 0, 'low'), (2, 'B2B-Q1', 'direct', 1, 1, 'medium');
