-- ============================================================================
-- Dimfact Enterprise Benchmark DB (PostgreSQL 15) — Schema: enterprise_bench
-- Covers 15 real-world DW & messy RDBMS patterns across 16 coherent tables.
-- ============================================================================

CREATE SCHEMA IF NOT EXISTS enterprise_bench;

DROP TABLE IF EXISTS enterprise_bench.daily_account_balances CASCADE;
DROP TABLE IF EXISTS enterprise_bench.cdc_inventory_moves CASCADE;
DROP TABLE IF EXISTS enterprise_bench.marketing_flags CASCADE;
DROP TABLE IF EXISTS enterprise_bench.fx_rates CASCADE;
DROP TABLE IF EXISTS enterprise_bench.course_attendance CASCADE;
DROP TABLE IF EXISTS enterprise_bench.payments_ewallet CASCADE;
DROP TABLE IF EXISTS enterprise_bench.payments_bank CASCADE;
DROP TABLE IF EXISTS enterprise_bench.ticket_assignees CASCADE;
DROP TABLE IF EXISTS enterprise_bench.support_tickets CASCADE;
DROP TABLE IF EXISTS enterprise_bench.audit_events CASCADE;
DROP TABLE IF EXISTS enterprise_bench.shipments CASCADE;
DROP TABLE IF EXISTS enterprise_bench.contract_lines CASCADE;
DROP TABLE IF EXISTS enterprise_bench.customers CASCADE;
DROP TABLE IF EXISTS enterprise_bench.employees CASCADE;
DROP TABLE IF EXISTS enterprise_bench.org_departments CASCADE;
DROP TABLE IF EXISTS enterprise_bench.org_branches CASCADE;
DROP TABLE IF EXISTS enterprise_bench.org_regions CASCADE;

-- P01: Snowflake 3-level hierarchy (regions -> branches -> departments)
CREATE TABLE enterprise_bench.org_regions (
    region_id INTEGER PRIMARY KEY,
    "RegionName" VARCHAR(80) NOT NULL,
    country_code VARCHAR(10) NOT NULL
);

CREATE TABLE enterprise_bench.org_branches (
    branch_id INTEGER PRIMARY KEY,
    region_id INTEGER NOT NULL,
    "BranchName" VARCHAR(100) NOT NULL,
    city VARCHAR(80) NOT NULL
);

CREATE TABLE enterprise_bench.org_departments (
    dept_id INTEGER PRIMARY KEY,
    branch_id INTEGER NOT NULL,
    "DeptName" VARCHAR(100) NOT NULL,
    cost_center VARCHAR(30) NOT NULL
);

-- P02: Ragged self-referencing hierarchy + duplicates + soft delete + mixed case
CREATE TABLE enterprise_bench.employees (
    emp_id INTEGER NOT NULL,
    "EmpCode" VARCHAR(30) NOT NULL,
    "FullName" VARCHAR(120) NOT NULL,
    manager_id INTEGER,
    dept_id INTEGER,
    job_title VARCHAR(80) NOT NULL,
    updated_at TIMESTAMP NOT NULL,
    deleted_at TIMESTAMP
);

-- P03 & P14: SCD2 candidate + Vietnamese Unicode + apostrophe + spaces + NULL + BIGINT
CREATE TABLE enterprise_bench.customers (
    customer_id BIGINT NOT NULL,
    "TenKhachHang" VARCHAR(160) NOT NULL,
    tier VARCHAR(30) NOT NULL,
    city VARCHAR(80) NOT NULL,
    email VARCHAR(150),
    updated_at TIMESTAMPTZ NOT NULL,
    deleted_at TIMESTAMPTZ
);

-- P04 & P13/P14: Composite natural key (NO PK/FK) + duplicates + refund negative + orphan 99999 + NUMERIC(18,4)
CREATE TABLE enterprise_bench.contract_lines (
    "MaHopDong" VARCHAR(40) NOT NULL,
    line_seq INTEGER NOT NULL,
    customer_id BIGINT,
    product_code VARCHAR(40) NOT NULL,
    branch_id INTEGER NOT NULL,
    unit_price NUMERIC(18, 4) NOT NULL,
    qty INTEGER NOT NULL,
    discount_pct NUMERIC(5, 2) NOT NULL DEFAULT 0,
    currency_code VARCHAR(10) NOT NULL,
    created_date DATE NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL
);

-- P05: Role-playing dimension (2 FKs to org_branches) + Accumulating Snapshot (3 milestone dates) + orphan branch 888
CREATE TABLE enterprise_bench.shipments (
    shipment_id INTEGER PRIMARY KEY,
    contract_code VARCHAR(40) NOT NULL,
    sender_branch_id INTEGER NOT NULL,
    receiver_branch_id INTEGER NOT NULL,
    order_date DATE NOT NULL,
    ship_date DATE,
    delivery_date DATE,
    status VARCHAR(30) NOT NULL,
    shipping_cost NUMERIC(12, 2) NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL
);

-- P06 & P14: Polymorphic entity_type + entity_id (NO SQL FK) + JSONB schema drift + orphan 99999
CREATE TABLE enterprise_bench.audit_events (
    event_id BIGINT PRIMARY KEY,
    entity_type VARCHAR(40) NOT NULL,
    entity_id BIGINT NOT NULL,
    actor_emp_id INTEGER,
    action_code VARCHAR(50) NOT NULL,
    duration_ms INTEGER NOT NULL,
    payload_json JSONB,
    event_ts TIMESTAMPTZ NOT NULL
);

-- P07: Many-to-Many Bridge with weighting factor
CREATE TABLE enterprise_bench.support_tickets (
    ticket_id INTEGER PRIMARY KEY,
    customer_id BIGINT NOT NULL,
    priority VARCHAR(20) NOT NULL,
    resolution_hours NUMERIC(8, 2) NOT NULL,
    opened_date DATE NOT NULL
);

CREATE TABLE enterprise_bench.ticket_assignees (
    ticket_id INTEGER NOT NULL,
    emp_id INTEGER NOT NULL,
    allocation_weight NUMERIC(5, 2) NOT NULL,
    assigned_at TIMESTAMP NOT NULL
);

-- P08: Multi-source parallel event streams (different column names needing UNION ALL)
CREATE TABLE enterprise_bench.payments_bank (
    bank_txn_id VARCHAR(40) PRIMARY KEY,
    contract_code VARCHAR(40) NOT NULL,
    customer_id BIGINT NOT NULL,
    paid_amount NUMERIC(18, 2) NOT NULL,
    paid_at TIMESTAMPTZ NOT NULL
);

CREATE TABLE enterprise_bench.payments_ewallet (
    wallet_txn_id VARCHAR(40) PRIMARY KEY,
    contract_ref VARCHAR(40) NOT NULL,
    customer_id BIGINT NOT NULL,
    amount_vnd NUMERIC(18, 2) NOT NULL,
    txn_time TIMESTAMPTZ NOT NULL
);

-- P09: Factless event table (ZERO numeric measure columns)
CREATE TABLE enterprise_bench.course_attendance (
    attendance_id INTEGER PRIMARY KEY,
    emp_id INTEGER NOT NULL,
    course_code VARCHAR(30) NOT NULL,
    branch_id INTEGER NOT NULL,
    attend_date DATE NOT NULL,
    is_present BOOLEAN NOT NULL
);

-- P10: Multi-currency composite-key lookup (2-column join: currency_code + rate_date)
CREATE TABLE enterprise_bench.fx_rates (
    rate_date DATE NOT NULL,
    currency_code VARCHAR(10) NOT NULL,
    vnd_rate NUMERIC(14, 4) NOT NULL
);

-- P11: Semi-additive Periodic Snapshot (ending_balance cannot be summed across dates)
CREATE TABLE enterprise_bench.daily_account_balances (
    balance_date DATE NOT NULL,
    customer_id BIGINT NOT NULL,
    branch_id INTEGER NOT NULL,
    ending_balance NUMERIC(18, 2) NOT NULL,
    credit_limit NUMERIC(18, 2) NOT NULL
);

-- P12: Airbyte/Debezium-style CDC event stream (2-col ordering log_file + log_pos + soft delete)
CREATE TABLE enterprise_bench.cdc_inventory_moves (
    move_id INTEGER NOT NULL,
    branch_id INTEGER NOT NULL,
    sku VARCHAR(40) NOT NULL,
    delta_qty INTEGER NOT NULL,
    _ab_cdc_log_file VARCHAR(40) NOT NULL,
    _ab_cdc_log_pos BIGINT NOT NULL,
    _ab_cdc_updated_at TIMESTAMPTZ NOT NULL,
    _ab_cdc_deleted_at TIMESTAMPTZ
);

-- P13: Junk / low-cardinality flags
CREATE TABLE enterprise_bench.marketing_flags (
    flag_id INTEGER PRIMARY KEY,
    campaign_code VARCHAR(30) NOT NULL,
    channel VARCHAR(30) NOT NULL,
    is_vip_offer BOOLEAN NOT NULL,
    is_auto_renew BOOLEAN NOT NULL,
    risk_flag VARCHAR(20) NOT NULL
);

-- ================= SEED DATA (WAVE 1) =================

INSERT INTO enterprise_bench.org_regions VALUES
    (1, 'Mien Bac', 'VN'),
    (2, 'Mien Nam', 'VN');

INSERT INTO enterprise_bench.org_branches VALUES
    (10, 1, 'Chi nhanh Ha Noi', 'Ha Noi'),
    (20, 2, 'Chi nhanh TP.HCM', 'Ho Chi Minh'),
    (30, 2, 'Chi nhanh Can Tho', 'Can Tho');

INSERT INTO enterprise_bench.org_departments VALUES
    (100, 10, 'Kinh doanh Doanh nghiep', 'CC-HN-01'),
    (200, 20, 'Van hanh & Giao nhan', 'CC-HCM-02'),
    (300, 20, 'Cham soc Khach hang', 'CC-HCM-03');

-- Ragged tree: emp 1 (CEO, NULL) -> emp 2 (Director) -> emp 3 (Staff); emp 4 reports straight to CEO!
-- Duplicate emp 2 (older & newer), soft-deleted emp 5
INSERT INTO enterprise_bench.employees VALUES
    (1, 'EMP-001', 'Tran Minh Quan', NULL, 100, 'CEO', '2025-01-01 08:00:00', NULL),
    (2, 'EMP-002', 'Nguyen Thi Lan', 1, 100, 'Sales Lead', '2025-01-05 08:00:00', NULL),
    (2, 'EMP-002', 'Nguyen Thi Lan', 1, 100, 'Sales Director', '2025-02-10 09:00:00', NULL),
    (3, 'EMP-003', 'Le Hoang Phuc', 2, 200, 'Account Exec', '2025-01-15 10:00:00', NULL),
    (4, 'EMP-004', 'Pham Thu Trang', 1, 300, 'CS Specialist', '2025-01-20 11:00:00', NULL),
    (5, 'EMP-005', 'Vo Quoc Dat', 2, 200, 'Former Staff', '2025-02-01 12:00:00', '2025-02-28 17:00:00');

-- Unicode, apostrophe, spaces, NULL, empty string, BIGINT ID
INSERT INTO enterprise_bench.customers VALUES
    (1001, '  Công ty TNHH Ánh Dương — Hà Nội  ', 'Silver', 'Ha Noi', 'contact@anhduong.vn', '2025-01-10 08:00:00+07', NULL),
    (1002, 'O''Brien & Co. Logistics', 'Gold', 'Ho Chi Minh', NULL, '2025-01-12 09:30:00+07', NULL),
    (1003, 'Tập đoàn Sao Việt', 'Enterprise', 'Ho Chi Minh', '', '2025-01-15 10:00:00+07', NULL),
    (9007199254740993, 'BigInt Corp Global', 'Silver', 'Can Tho', 'big@global.io', '2025-01-20 11:00:00+07', NULL);

-- Composite key + duplicate + refund (-1 qty) + orphan customer 99999 + NULL customer + multi-currency
INSERT INTO enterprise_bench.contract_lines VALUES
    ('HD-2025-01', 1, 1001, 'SKU-ERP', 10, 1200.5000, 2, 5.00, 'USD', '2025-01-15', '2025-01-15 09:00:00+07'),
    ('HD-2025-01', 1, 1001, 'SKU-ERP', 10, 1250.7500, 2, 5.00, 'USD', '2025-01-15', '2025-01-16 14:00:00+07'),
    ('HD-2025-01', 2, 1001, 'SKU-SUP', 10, 5000000.0000, 1, 0.00, 'VND', '2025-01-15', '2025-01-15 09:05:00+07'),
    ('HD-2025-02', 1, 1002, 'SKU-ERP', 20, 1200.0000, -1, 0.00, 'USD', '2025-02-01', '2025-02-01 10:00:00+07'),
    ('HD-2025-03', 1, 99999, 'SKU-CLD', 20, 800.2500, 3, 10.00, 'EUR', '2025-02-10', '2025-02-10 11:00:00+07'),
    ('HD-2025-04', 1, NULL, 'SKU-CLD', 30, 0.0000, 1, 0.00, 'VND', '2025-02-12', '2025-02-12 12:00:00+07'),
    ('HD-2025-05', 1, 9007199254740993, 'SKU-ERP', 30, 999.9999, 4, 2.50, 'USD', '2025-02-15', '2025-02-15 15:00:00+07');

INSERT INTO enterprise_bench.shipments VALUES
    (7001, 'HD-2025-01', 10, 20, '2025-01-15', '2025-01-16', '2025-01-18', 'delivered', 350000.00, '2025-01-18 16:00:00+07'),
    (7002, 'HD-2025-02', 20, 30, '2025-02-01', '2025-02-02', NULL, 'in_transit', 220000.00, '2025-02-02 09:00:00+07'),
    (7003, 'HD-2025-03', 10, 888, '2025-02-10', NULL, NULL, 'pending', 180000.00, '2025-02-10 12:00:00+07');

-- Polymorphic + JSONB drift + orphan 99999
INSERT INTO enterprise_bench.audit_events VALUES
    (8001, 'Customer', 1001, 2, 'UPDATE_TIER', 45, '{"source":"web","old":"Bronze","new":"Silver"}'::jsonb, '2025-01-10 08:05:00+07'),
    (8002, 'Employee', 3, 1, 'APPROVE_DEAL', 120, '{"source":"mobile","amount":2500}'::jsonb, '2025-01-16 14:10:00+07'),
    (8003, 'Branch', 20, 4, 'STOCK_AUDIT', 310, '{"nested":{"ok":true,"tags":["q1","hcm"]}}'::jsonb, '2025-02-05 10:00:00+07'),
    (8004, 'Customer', 99999, 2, 'SYNC_RETRY', 15, NULL, '2025-02-10 11:05:00+07');

INSERT INTO enterprise_bench.support_tickets VALUES
    (301, 1001, 'high', 6.50, '2025-01-20'),
    (302, 1002, 'medium', 12.00, '2025-02-04');

INSERT INTO enterprise_bench.ticket_assignees VALUES
    (301, 3, 0.60, '2025-01-20 09:00:00'),
    (301, 4, 0.40, '2025-01-20 09:30:00'),
    (302, 4, 1.00, '2025-02-04 10:00:00');

INSERT INTO enterprise_bench.payments_bank VALUES
    ('BNK-01', 'HD-2025-01', 1001, 60000000.00, '2025-01-17 10:00:00+07'),
    ('BNK-02', 'HD-2025-05', 9007199254740993, 95000000.00, '2025-02-16 11:00:00+07');

INSERT INTO enterprise_bench.payments_ewallet VALUES
    ('EWL-01', 'HD-2025-01', 1001, 5000000.00, '2025-01-17 10:30:00+07'),
    ('EWL-02', 'HD-2025-03', 99999, 12000000.00, '2025-02-11 08:15:00+07');

INSERT INTO enterprise_bench.course_attendance VALUES
    (401, 2, 'SQL-101', 10, '2025-01-25', TRUE),
    (402, 3, 'SQL-101', 20, '2025-01-25', TRUE),
    (403, 4, 'DBT-201', 20, '2025-02-08', FALSE);

INSERT INTO enterprise_bench.fx_rates VALUES
    ('2025-01-15', 'VND', 1.0000),
    ('2025-01-15', 'USD', 25300.0000),
    ('2025-02-01', 'USD', 25450.0000),
    ('2025-02-10', 'EUR', 27100.5000),
    ('2025-02-12', 'VND', 1.0000),
    ('2025-02-15', 'USD', 25500.0000);

INSERT INTO enterprise_bench.daily_account_balances VALUES
    ('2025-01-31', 1001, 10, 150000000.00, 300000000.00),
    ('2025-02-28', 1001, 10, 180000000.00, 300000000.00),
    ('2025-01-31', 1002, 20, 85000000.00, 200000000.00),
    ('2025-02-28', 1002, 20, 62000000.00, 200000000.00);

-- CDC stream with same timestamp tiebreaker -> must order by (log_file, log_pos)!
INSERT INTO enterprise_bench.cdc_inventory_moves VALUES
    (601, 10, 'SKU-ERP', 10, 'mysql-bin.000001', 100, '2025-01-15 09:00:00+07', NULL),
    (601, 10, 'SKU-ERP', 12, 'mysql-bin.000001', 250, '2025-01-15 09:00:00+07', NULL),
    (602, 20, 'SKU-CLD', 5,  'mysql-bin.000001', 300, '2025-01-16 10:00:00+07', NULL),
    (602, 20, 'SKU-CLD', 5,  'mysql-bin.000001', 420, '2025-01-16 10:05:00+07', '2025-01-16 10:05:00+07'),
    (603, 30, 'SKU-SUP', -2, 'mysql-bin.000002', 50,  '2025-02-01 08:00:00+07', NULL);

INSERT INTO enterprise_bench.marketing_flags VALUES
    (1, 'TET-2025', 'online', TRUE, FALSE, 'low'),
    (2, 'B2B-Q1', 'direct', TRUE, TRUE, 'medium');
