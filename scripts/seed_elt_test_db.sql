-- ============================================================================
-- Dimfact Local ELT Test Database — Wave 1 Seed (Airbyte CDC Raw -> Kimball DW)
-- Schemas:
--   raw_cdc : Raw CDC source tables (with _ab_cdc_* & _airbyte_extracted_at)
--   stg     : Target schema for dbt Staging models (stg_*)
--   dw      : Target schema for dbt Dimension & Fact models (dim_*, fact_*)
--   dw_meta : Metadata schema for pipeline_state & etl_batch_history
--
-- Covers realistic ELT test cases:
--   1. Initial CDC snapshot (mysql-bin.000001) + incremental updates (mysql-bin.000002)
--   2. SCD Type 2 attribute changes (customer tier/city, product price, branch manager)
--   3. Soft deletes (_ab_cdc_deleted_at IS NOT NULL)
--   4. Ingestion duplicates (same grain + same log_file/log_pos, different _airbyte_extracted_at)
--   5. Dirty strings (extra whitespace, mixed case emails) for Staging cleanup tests
--   6. Orphan foreign keys (customer_id=999, product_id=9999) for Kimball Unknown Member (SK = -1)
--   7. Multi-table Dim join (products + categories) & Multi-table Fact join (orders + order_items + payments)
-- ============================================================================

CREATE SCHEMA IF NOT EXISTS raw_cdc;
CREATE SCHEMA IF NOT EXISTS stg;
CREATE SCHEMA IF NOT EXISTS dw;
CREATE SCHEMA IF NOT EXISTS dw_meta;

-- ----------------------------------------------------------------------------
-- 1. raw_cdc.raw_branches (Chi nhánh / Cửa hàng)
-- ----------------------------------------------------------------------------
DROP TABLE IF EXISTS raw_cdc.raw_branches CASCADE;
CREATE TABLE raw_cdc.raw_branches (
    branch_id              INTEGER NOT NULL,
    branch_code            VARCHAR(20) NOT NULL,
    branch_name            VARCHAR(120) NOT NULL,
    city                   VARCHAR(80) NOT NULL,
    region                 VARCHAR(40) NOT NULL,
    manager_name           VARCHAR(100),
    is_active              BOOLEAN DEFAULT TRUE,
    created_at             TIMESTAMP WITHOUT TIME ZONE NOT NULL,
    updated_at             TIMESTAMP WITHOUT TIME ZONE NOT NULL,
    _ab_cdc_log_file       TEXT NOT NULL,
    _ab_cdc_log_pos        BIGINT NOT NULL,
    _ab_cdc_cursor         BIGINT NOT NULL,
    _ab_cdc_updated_at     TIMESTAMP WITHOUT TIME ZONE NOT NULL,
    _ab_cdc_deleted_at     TIMESTAMP WITHOUT TIME ZONE,
    _airbyte_extracted_at  TIMESTAMP WITHOUT TIME ZONE NOT NULL
);

INSERT INTO raw_cdc.raw_branches VALUES
-- Initial snapshot (mysql-bin.000001)
(1, 'BR-HN01', '  Chi nhánh Hoàn Kiếm  ', 'Hà Nội',        'Miền Bắc',   'Nguyễn Văn An',  TRUE,  '2025-01-01 08:00:00', '2026-01-01 08:00:00', 'mysql-bin.000001', 100, 100000100, '2026-01-01 08:00:00', NULL, '2026-01-01 08:05:00'),
(2, 'BR-HCM1', 'Chi nhánh Quận 1',        'TP.HCM',        'Miền Nam',   'Trần Thị Bình',  TRUE,  '2025-01-01 08:00:00', '2026-01-01 08:00:00', 'mysql-bin.000001', 110, 100000110, '2026-01-01 08:00:00', NULL, '2026-01-01 08:05:00'),
(3, 'BR-DN01', 'Chi nhánh Hải Châu',      'Đà Nẵng',       'Miền Trung', 'Lê Minh Cường',  TRUE,  '2025-02-15 08:00:00', '2026-01-01 08:00:00', 'mysql-bin.000001', 120, 100000120, '2026-01-01 08:00:00', NULL, '2026-01-01 08:05:00'),
(4, 'BR-HP01', 'Chi nhánh Ngô Quyền',     'Hải Phòng',     'Miền Bắc',   'Phạm Thu Dung',  TRUE,  '2025-03-10 08:00:00', '2026-01-01 08:00:00', 'mysql-bin.000001', 130, 100000130, '2026-01-01 08:00:00', NULL, '2026-01-01 08:05:00'),
(5, 'BR-CT01', 'Chi nhánh Ninh Kiều',     'Cần Thơ',       'Miền Nam',   'Võ Hoàng Em',    TRUE,  '2025-06-01 08:00:00', '2026-01-01 08:00:00', 'mysql-bin.000001', 140, 100000140, '2026-01-01 08:00:00', NULL, '2026-01-01 08:05:00'),
-- CDC update (mysql-bin.000002): Branch 1 đổi quản lý, Branch 5 tạm ngưng
(1, 'BR-HN01', 'Chi nhánh Hoàn Kiếm',     'Hà Nội',        'Miền Bắc',   'Đặng Quốc Hùng', TRUE,  '2025-01-01 08:00:00', '2026-02-01 09:30:00', 'mysql-bin.000002', 200, 200000200, '2026-02-01 09:30:00', NULL, '2026-02-01 09:35:00'),
(5, 'BR-CT01', 'Chi nhánh Ninh Kiều',     'Cần Thơ',       'Miền Nam',   'Võ Hoàng Em',    FALSE, '2025-06-01 08:00:00', '2026-02-15 17:00:00', 'mysql-bin.000002', 210, 200000210, '2026-02-15 17:00:00', NULL, '2026-02-15 17:05:00');

-- ----------------------------------------------------------------------------
-- 2. raw_cdc.raw_categories (Danh mục sản phẩm — dùng để join vào dim_products)
-- ----------------------------------------------------------------------------
DROP TABLE IF EXISTS raw_cdc.raw_categories CASCADE;
CREATE TABLE raw_cdc.raw_categories (
    category_id            INTEGER NOT NULL,
    category_code          VARCHAR(30) NOT NULL,
    category_name          VARCHAR(100) NOT NULL,
    department             VARCHAR(60) NOT NULL,
    commission_rate        NUMERIC(5, 4) NOT NULL,
    updated_at             TIMESTAMP WITHOUT TIME ZONE NOT NULL,
    _ab_cdc_log_file       TEXT NOT NULL,
    _ab_cdc_log_pos        BIGINT NOT NULL,
    _ab_cdc_cursor         BIGINT NOT NULL,
    _ab_cdc_updated_at     TIMESTAMP WITHOUT TIME ZONE NOT NULL,
    _ab_cdc_deleted_at     TIMESTAMP WITHOUT TIME ZONE,
    _airbyte_extracted_at  TIMESTAMP WITHOUT TIME ZONE NOT NULL
);

INSERT INTO raw_cdc.raw_categories VALUES
(10, 'CAT-LAP', 'Laptop & Ultrabook',   'Electronics', 0.0500, '2026-01-01 08:00:00', 'mysql-bin.000001', 100, 100000100, '2026-01-01 08:00:00', NULL, '2026-01-01 08:05:00'),
(20, 'CAT-PHN', 'Điện thoại thông minh','Electronics', 0.0450, '2026-01-01 08:00:00', 'mysql-bin.000001', 110, 100000110, '2026-01-01 08:00:00', NULL, '2026-01-01 08:05:00'),
(30, 'CAT-ACC', 'Phụ kiện công nghệ',   'Accessories', 0.1200, '2026-01-01 08:00:00', 'mysql-bin.000001', 120, 100000120, '2026-01-01 08:00:00', NULL, '2026-01-01 08:05:00'),
(40, 'CAT-AUD', 'Âm thanh & Tai nghe',  'Accessories', 0.1000, '2026-01-01 08:00:00', 'mysql-bin.000001', 130, 100000130, '2026-01-01 08:00:00', NULL, '2026-01-01 08:05:00'),
(50, 'CAT-MON', 'Màn hình máy tính',    'Electronics', 0.0600, '2026-01-01 08:00:00', 'mysql-bin.000001', 140, 100000140, '2026-01-01 08:00:00', NULL, '2026-01-01 08:05:00'),
(60, 'CAT-NET', 'Thiết bị mạng',        'Networking',  0.0800, '2026-01-01 08:00:00', 'mysql-bin.000001', 150, 100000150, '2026-01-01 08:00:00', NULL, '2026-01-01 08:05:00'),
-- CDC update: tăng commission_rate cho Accessories
(30, 'CAT-ACC', 'Phụ kiện & Gaming',    'Accessories', 0.1350, '2026-02-10 10:00:00', 'mysql-bin.000002', 200, 200000200, '2026-02-10 10:00:00', NULL, '2026-02-10 10:05:00');

-- ----------------------------------------------------------------------------
-- 3. raw_cdc.raw_products (Sản phẩm — SCD2 price change + soft delete + duplicate)
-- ----------------------------------------------------------------------------
DROP TABLE IF EXISTS raw_cdc.raw_products CASCADE;
CREATE TABLE raw_cdc.raw_products (
    product_id             INTEGER NOT NULL,
    sku                    VARCHAR(40) NOT NULL,
    product_name           VARCHAR(160) NOT NULL,
    category_id            INTEGER NOT NULL,
    brand                  VARCHAR(60) NOT NULL,
    unit_cost              NUMERIC(14, 2) NOT NULL,
    list_price             NUMERIC(14, 2) NOT NULL,
    status                 VARCHAR(20) NOT NULL,
    updated_at             TIMESTAMP WITHOUT TIME ZONE NOT NULL,
    _ab_cdc_log_file       TEXT NOT NULL,
    _ab_cdc_log_pos        BIGINT NOT NULL,
    _ab_cdc_cursor         BIGINT NOT NULL,
    _ab_cdc_updated_at     TIMESTAMP WITHOUT TIME ZONE NOT NULL,
    _ab_cdc_deleted_at     TIMESTAMP WITHOUT TIME ZONE,
    _airbyte_extracted_at  TIMESTAMP WITHOUT TIME ZONE NOT NULL
);

INSERT INTO raw_cdc.raw_products VALUES
-- Initial snapshot (mysql-bin.000001)
(101, 'SKU-LAP-001', 'ThinkPad X1 Carbon Gen 12',   10, 'Lenovo',   32000000, 41900000, 'active', '2026-01-02 09:00:00', 'mysql-bin.000001', 100, 100000100, '2026-01-02 09:00:00', NULL, '2026-01-02 09:05:00'),
(102, 'SKU-LAP-002', 'MacBook Air M3 15-inch',      10, 'Apple',    28500000, 35900000, 'active', '2026-01-02 09:00:00', 'mysql-bin.000001', 110, 100000110, '2026-01-02 09:00:00', NULL, '2026-01-02 09:05:00'),
(103, 'SKU-LAP-003', 'Dell XPS 13 OLED',            10, 'Dell',     27000000, 34500000, 'active', '2026-01-02 09:00:00', 'mysql-bin.000001', 120, 100000120, '2026-01-02 09:00:00', NULL, '2026-01-02 09:05:00'),
(104, 'SKU-PHN-001', 'iPhone 16 Pro 256GB',         20, 'Apple',    24500000, 30990000, 'active', '2026-01-02 09:00:00', 'mysql-bin.000001', 130, 100000130, '2026-01-02 09:00:00', NULL, '2026-01-02 09:05:00'),
(105, 'SKU-PHN-002', 'Galaxy S25 Ultra 256GB',      20, 'Samsung',  23000000, 29990000, 'active', '2026-01-02 09:00:00', 'mysql-bin.000001', 140, 100000140, '2026-01-02 09:00:00', NULL, '2026-01-02 09:05:00'),
(106, 'SKU-ACC-001', 'MX Master 3S Wireless Mouse', 30, 'Logitech',  1650000,  2490000, 'active', '2026-01-02 09:00:00', 'mysql-bin.000001', 150, 100000150, '2026-01-02 09:00:00', NULL, '2026-01-02 09:05:00'),
(107, 'SKU-ACC-002', 'Keychron Q1 Pro Keyboard',    30, 'Keychron',  3100000,  4590000, 'active', '2026-01-02 09:00:00', 'mysql-bin.000001', 160, 100000160, '2026-01-02 09:00:00', NULL, '2026-01-02 09:05:00'),
(108, 'SKU-AUD-001', 'Sony WH-1000XM5',             40, 'Sony',      5800000,  8490000, 'active', '2026-01-02 09:00:00', 'mysql-bin.000001', 170, 100000170, '2026-01-02 09:00:00', NULL, '2026-01-02 09:05:00'),
(109, 'SKU-AUD-002', 'AirPods Pro 2 USB-C',         40, 'Apple',     4400000,  6190000, 'active', '2026-01-02 09:00:00', 'mysql-bin.000001', 180, 100000180, '2026-01-02 09:00:00', NULL, '2026-01-02 09:05:00'),
(110, 'SKU-MON-001', 'Dell UltraSharp U2723QE 4K',  50, 'Dell',     10500000, 14200000, 'active', '2026-01-02 09:00:00', 'mysql-bin.000001', 190, 100000190, '2026-01-02 09:00:00', NULL, '2026-01-02 09:05:00'),
(111, 'SKU-NET-001', 'Asus RT-AX88U Pro WiFi 6',    60, 'Asus',      4900000,  6990000, 'active', '2026-01-02 09:00:00', 'mysql-bin.000001', 200, 100000200, '2026-01-02 09:00:00', NULL, '2026-01-02 09:05:00'),
(112, 'SKU-ACC-OLD', 'USB-C Hub Legacy v1',         30, 'Anker',      450000,   890000, 'active', '2026-01-02 09:00:00', 'mysql-bin.000001', 210, 100000210, '2026-01-02 09:00:00', NULL, '2026-01-02 09:05:00'),
-- Ingestion duplicate (same product_id=101, same log_file & log_pos, later _airbyte_extracted_at)
(101, 'SKU-LAP-001', 'ThinkPad X1 Carbon Gen 12',   10, 'Lenovo',   32000000, 41900000, 'active', '2026-01-02 09:00:00', 'mysql-bin.000001', 100, 100000100, '2026-01-02 09:00:00', NULL, '2026-01-02 09:12:00'),
-- CDC updates (mysql-bin.000002): price adjustments + soft delete
(102, 'SKU-LAP-002', 'MacBook Air M3 15-inch',      10, 'Apple',    27800000, 33900000, 'active',       '2026-02-05 11:00:00', 'mysql-bin.000002', 300, 200000300, '2026-02-05 11:00:00', NULL,                  '2026-02-05 11:05:00'),
(108, 'SKU-AUD-001', 'Sony WH-1000XM5',             40, 'Sony',      5600000,  7990000, 'active',       '2026-02-12 14:20:00', 'mysql-bin.000002', 310, 200000310, '2026-02-12 14:20:00', NULL,                  '2026-02-12 14:25:00'),
(112, 'SKU-ACC-OLD', 'USB-C Hub Legacy v1',         30, 'Anker',      450000,   890000, 'discontinued', '2026-02-20 16:00:00', 'mysql-bin.000002', 320, 200000320, '2026-02-20 16:00:00', '2026-02-20 16:00:00', '2026-02-20 16:05:00');

-- ----------------------------------------------------------------------------
-- 4. raw_cdc.raw_customers (Khách hàng — dirty strings, SCD2 tier/city, soft-delete)
-- ----------------------------------------------------------------------------
DROP TABLE IF EXISTS raw_cdc.raw_customers CASCADE;
CREATE TABLE raw_cdc.raw_customers (
    customer_id            INTEGER NOT NULL,
    customer_code          VARCHAR(30) NOT NULL,
    full_name              VARCHAR(120) NOT NULL,
    email                  VARCHAR(140),
    phone                  VARCHAR(30),
    city                   VARCHAR(80) NOT NULL,
    loyalty_tier           VARCHAR(20) NOT NULL,
    customer_segment       VARCHAR(30) NOT NULL,
    signup_date            DATE NOT NULL,
    updated_at             TIMESTAMP WITHOUT TIME ZONE NOT NULL,
    _ab_cdc_log_file       TEXT NOT NULL,
    _ab_cdc_log_pos        BIGINT NOT NULL,
    _ab_cdc_cursor         BIGINT NOT NULL,
    _ab_cdc_updated_at     TIMESTAMP WITHOUT TIME ZONE NOT NULL,
    _ab_cdc_deleted_at     TIMESTAMP WITHOUT TIME ZONE,
    _airbyte_extracted_at  TIMESTAMP WITHOUT TIME ZONE NOT NULL
);

INSERT INTO raw_cdc.raw_customers VALUES
-- Initial snapshot (mysql-bin.000001)
(1,  'CUS-0001', '  Nguyễn Minh Tuấn  ', 'TUAN.NM@example.com',    '0901-234-567', 'Hà Nội',    'silver',   'B2C', '2025-03-12', '2026-01-03 08:00:00', 'mysql-bin.000001', 100, 100000100, '2026-01-03 08:00:00', NULL, '2026-01-03 08:05:00'),
(2,  'CUS-0002', 'Trần Ngọc Lan',        'lan.tn@example.com',     '0902 345 678', 'TP.HCM',    'gold',     'B2C', '2025-04-01', '2026-01-03 08:00:00', 'mysql-bin.000001', 110, 100000110, '2026-01-03 08:00:00', NULL, '2026-01-03 08:05:00'),
(3,  'CUS-0003', 'Lê Hoàng Phúc',        'phuc.lh@example.com',    '0903456789',   'Đà Nẵng',   'bronze',   'B2C', '2025-05-19', '2026-01-03 08:00:00', 'mysql-bin.000001', 120, 100000120, '2026-01-03 08:00:00', NULL, '2026-01-03 08:05:00'),
(4,  'CUS-0004', 'Công ty TNHH Sao Việt','procurement@saoviet.vn', '024-3888-9999','Hà Nội',    'platinum', 'B2B', '2024-11-10', '2026-01-03 08:00:00', 'mysql-bin.000001', 130, 100000130, '2026-01-03 08:00:00', NULL, '2026-01-03 08:05:00'),
(5,  'CUS-0005', 'Phạm Gia Huy',         'huy.pg@example.com',     '0912345678',   'Hải Phòng', 'silver',   'B2C', '2025-06-22', '2026-01-03 08:00:00', 'mysql-bin.000001', 140, 100000140, '2026-01-03 08:00:00', NULL, '2026-01-03 08:05:00'),
(6,  'CUS-0006', 'Hoàng Thảo Vy',        'vy.ht@example.com',      '0913456789',   'TP.HCM',    'bronze',   'B2C', '2025-07-05', '2026-01-03 08:00:00', 'mysql-bin.000001', 150, 100000150, '2026-01-03 08:00:00', NULL, '2026-01-03 08:05:00'),
(7,  'CUS-0007', 'Vũ Đức Mạnh',          'manh.vd@example.com',    '0914567890',   'Hà Nội',    'gold',     'B2C', '2025-08-14', '2026-01-03 08:00:00', 'mysql-bin.000001', 160, 100000160, '2026-01-03 08:00:00', NULL, '2026-01-03 08:05:00'),
(8,  'CUS-0008', 'CTCP Giải pháp Á Châu','it@achau.vn',            '028-3999-1111','TP.HCM',    'platinum', 'B2B', '2024-09-01', '2026-01-03 08:00:00', 'mysql-bin.000001', 170, 100000170, '2026-01-03 08:00:00', NULL, '2026-01-03 08:05:00'),
(9,  'CUS-0009', 'Đỗ Khánh Linh',        'linh.dk@example.com',    '0915678901',   'Cần Thơ',   'bronze',   'B2C', '2025-09-20', '2026-01-03 08:00:00', 'mysql-bin.000001', 180, 100000180, '2026-01-03 08:00:00', NULL, '2026-01-03 08:05:00'),
(10, 'CUS-0010', 'Bùi Quốc Bảo',         'bao.bq@example.com',     '0916789012',   'Đà Nẵng',   'silver',   'B2C', '2025-10-03', '2026-01-03 08:00:00', 'mysql-bin.000001', 190, 100000190, '2026-01-03 08:00:00', NULL, '2026-01-03 08:05:00'),
(11, 'CUS-0011', 'Ngô Thanh Hà',         'ha.nt@example.com',      '0917890123',   'Hà Nội',    'bronze',   'B2C', '2025-11-11', '2026-01-03 08:00:00', 'mysql-bin.000001', 200, 100000200, '2026-01-03 08:00:00', NULL, '2026-01-03 08:05:00'),
(12, 'CUS-0012', 'Dương Tuấn Kiệt',      'kiet.dt@example.com',    '0918901234',   'TP.HCM',    'silver',   'B2C', '2025-12-01', '2026-01-03 08:00:00', 'mysql-bin.000001', 210, 100000210, '2026-01-03 08:00:00', NULL, '2026-01-03 08:05:00'),
(13, 'CUS-0013', 'Lý Mỹ Duyên',          'duyen.lm@example.com',   '0919012345',   'Hải Phòng', 'bronze',   'B2C', '2025-12-18', '2026-01-03 08:00:00', 'mysql-bin.000001', 220, 100000220, '2026-01-03 08:00:00', NULL, '2026-01-03 08:05:00'),
(14, 'CUS-0014', 'Trịnh Công Sơn',       NULL,                     '0981112233',   'Đà Nẵng',   'gold',     'B2C', '2025-02-02', '2026-01-03 08:00:00', 'mysql-bin.000001', 230, 100000230, '2026-01-03 08:00:00', NULL, '2026-01-03 08:05:00'),
(15, 'CUS-0015', 'Tài khoản đóng test',  'closed@example.com',     '0982223344',   'Cần Thơ',   'bronze',   'B2C', '2025-01-15', '2026-01-03 08:00:00', 'mysql-bin.000001', 240, 100000240, '2026-01-03 08:00:00', NULL, '2026-01-03 08:05:00'),
-- Duplicate ingestion event for customer_id=2
(2,  'CUS-0002', 'Trần Ngọc Lan',        'lan.tn@example.com',     '0902 345 678', 'TP.HCM',    'gold',     'B2C', '2025-04-01', '2026-01-03 08:00:00', 'mysql-bin.000001', 110, 100000110, '2026-01-03 08:00:00', NULL, '2026-01-03 08:10:00'),
-- CDC updates (mysql-bin.000002): SCD2 tier upgrade, city relocation, soft-delete
(1,  'CUS-0001', 'Nguyễn Minh Tuấn',     'tuan.nm@example.com',    '0901-234-567', 'Hà Nội',    'gold',     'B2C', '2025-03-12', '2026-02-02 10:15:00', 'mysql-bin.000002', 400, 200000400, '2026-02-02 10:15:00', NULL,                  '2026-02-02 10:20:00'),
(3,  'CUS-0003', 'Lê Hoàng Phúc',        'phuc.lh@example.com',    '0903456789',   'TP.HCM',    'silver',   'B2C', '2025-05-19', '2026-02-08 13:00:00', 'mysql-bin.000002', 410, 200000410, '2026-02-08 13:00:00', NULL,                  '2026-02-08 13:05:00'),
(6,  'CUS-0006', 'Hoàng Thảo Vy',        'vy.ht@example.com',      '0913456789',   'TP.HCM',    'silver',   'B2C', '2025-07-05', '2026-02-18 15:45:00', 'mysql-bin.000002', 420, 200000420, '2026-02-18 15:45:00', NULL,                  '2026-02-18 15:50:00'),
(15, 'CUS-0015', 'Tài khoản đóng test',  'closed@example.com',     '0982223344',   'Cần Thơ',   'bronze',   'B2C', '2025-01-15', '2026-02-22 18:00:00', 'mysql-bin.000002', 430, 200000430, '2026-02-22 18:00:00', '2026-02-22 18:00:00', '2026-02-22 18:05:00');

-- ----------------------------------------------------------------------------
-- 5. raw_cdc.raw_orders (Đơn hàng — milestone dates + status updates + orphan customer_id=999)
-- ----------------------------------------------------------------------------
DROP TABLE IF EXISTS raw_cdc.raw_orders CASCADE;
CREATE TABLE raw_cdc.raw_orders (
    order_id               INTEGER NOT NULL,
    order_code             VARCHAR(30) NOT NULL,
    customer_id            INTEGER NOT NULL,
    branch_id              INTEGER NOT NULL,
    sales_channel          VARCHAR(30) NOT NULL,
    order_status           VARCHAR(25) NOT NULL,
    order_date             DATE NOT NULL,
    paid_at                TIMESTAMP WITHOUT TIME ZONE,
    shipped_at             TIMESTAMP WITHOUT TIME ZONE,
    delivered_at           TIMESTAMP WITHOUT TIME ZONE,
    shipping_fee           NUMERIC(12, 2) NOT NULL DEFAULT 0,
    voucher_discount       NUMERIC(12, 2) NOT NULL DEFAULT 0,
    total_amount           NUMERIC(14, 2) NOT NULL,
    updated_at             TIMESTAMP WITHOUT TIME ZONE NOT NULL,
    _ab_cdc_log_file       TEXT NOT NULL,
    _ab_cdc_log_pos        BIGINT NOT NULL,
    _ab_cdc_cursor         BIGINT NOT NULL,
    _ab_cdc_updated_at     TIMESTAMP WITHOUT TIME ZONE NOT NULL,
    _ab_cdc_deleted_at     TIMESTAMP WITHOUT TIME ZONE,
    _airbyte_extracted_at  TIMESTAMP WITHOUT TIME ZONE NOT NULL
);

INSERT INTO raw_cdc.raw_orders VALUES
-- Wave 1 orders (Jan-Feb 2026)
(1001, 'ORD-2026-1001', 1,   1, 'online',  'completed', '2026-01-05', '2026-01-05 09:10:00', '2026-01-05 14:00:00', '2026-01-07 10:30:00', 30000,  500000, 41430000, '2026-01-07 10:30:00', 'mysql-bin.000001', 500, 100000500, '2026-01-07 10:30:00', NULL, '2026-01-07 10:35:00'),
(1002, 'ORD-2026-1002', 2,   2, 'store',   'completed', '2026-01-06', '2026-01-06 11:00:00', '2026-01-06 11:05:00', '2026-01-06 11:10:00',     0,  200000, 35700000, '2026-01-06 11:10:00', 'mysql-bin.000001', 510, 100000510, '2026-01-06 11:10:00', NULL, '2026-01-06 11:15:00'),
(1003, 'ORD-2026-1003', 3,   3, 'online',  'completed', '2026-01-08', '2026-01-08 15:20:00', '2026-01-09 09:00:00', '2026-01-11 16:00:00', 35000,       0,  8525000, '2026-01-11 16:00:00', 'mysql-bin.000001', 520, 100000520, '2026-01-11 16:00:00', NULL, '2026-01-11 16:05:00'),
(1004, 'ORD-2026-1004', 4,   1, 'b2b',     'completed', '2026-01-10', '2026-01-10 10:00:00', '2026-01-11 08:30:00', '2026-01-12 14:00:00',     0, 2000000, 96100000, '2026-01-12 14:00:00', 'mysql-bin.000001', 530, 100000530, '2026-01-12 14:00:00', NULL, '2026-01-12 14:05:00'),
(1005, 'ORD-2026-1005', 5,   4, 'store',   'completed', '2026-01-12', '2026-01-12 13:15:00', '2026-01-12 13:20:00', '2026-01-12 13:20:00',     0,  100000, 29890000, '2026-01-12 13:20:00', 'mysql-bin.000001', 540, 100000540, '2026-01-12 13:20:00', NULL, '2026-01-12 13:25:00'),
(1006, 'ORD-2026-1006', 6,   2, 'online',  'cancelled', '2026-01-14', NULL,                  NULL,                  NULL,                  30000,       0,  6220000, '2026-01-14 19:00:00', 'mysql-bin.000001', 550, 100000550, '2026-01-14 19:00:00', NULL, '2026-01-14 19:05:00'),
(1007, 'ORD-2026-1007', 7,   1, 'online',  'completed', '2026-01-16', '2026-01-16 08:40:00', '2026-01-16 16:00:00', '2026-01-18 11:20:00', 25000,  300000, 30715000, '2026-01-18 11:20:00', 'mysql-bin.000001', 560, 100000560, '2026-01-18 11:20:00', NULL, '2026-01-18 11:25:00'),
(1008, 'ORD-2026-1008', 8,   2, 'b2b',     'completed', '2026-01-18', '2026-01-19 09:00:00', '2026-01-19 15:00:00', '2026-01-20 17:00:00',     0, 1500000, 75600000, '2026-01-20 17:00:00', 'mysql-bin.000001', 570, 100000570, '2026-01-20 17:00:00', NULL, '2026-01-20 17:05:00'),
(1009, 'ORD-2026-1009', 9,   5, 'store',   'completed', '2026-01-20', '2026-01-20 10:15:00', '2026-01-20 10:20:00', '2026-01-20 10:20:00',     0,       0,  7080000, '2026-01-20 10:20:00', 'mysql-bin.000001', 580, 100000580, '2026-01-20 10:20:00', NULL, '2026-01-20 10:25:00'),
(1010, 'ORD-2026-1010', 10,  3, 'online',  'completed', '2026-01-22', '2026-01-22 14:30:00', '2026-01-23 08:00:00', '2026-01-25 13:45:00', 40000,  200000, 14040000, '2026-01-25 13:45:00', 'mysql-bin.000001', 590, 100000590, '2026-01-25 13:45:00', NULL, '2026-01-25 13:50:00'),
(1011, 'ORD-2026-1011', 11,  1, 'online',  'completed', '2026-01-25', '2026-01-25 16:10:00', '2026-01-26 10:00:00', '2026-01-27 15:00:00', 25000,       0,  7015000, '2026-01-27 15:00:00', 'mysql-bin.000001', 600, 100000600, '2026-01-27 15:00:00', NULL, '2026-01-27 15:05:00'),
(1012, 'ORD-2026-1012', 12,  2, 'store',   'completed', '2026-01-28', '2026-01-28 11:45:00', '2026-01-28 11:50:00', '2026-01-28 11:50:00',     0,  500000, 34000000, '2026-01-28 11:50:00', 'mysql-bin.000001', 610, 100000610, '2026-01-28 11:50:00', NULL, '2026-01-28 11:55:00'),
-- Orphan customer_id=999 (tests Kimball Unknown Member SK = -1)
(1013, 'ORD-2026-1013', 999, 1, 'online',  'completed', '2026-01-30', '2026-01-30 09:00:00', '2026-01-30 15:00:00', '2026-02-01 10:00:00', 30000,       0,  8520000, '2026-02-01 10:00:00', 'mysql-bin.000001', 620, 100000620, '2026-02-01 10:00:00', NULL, '2026-02-01 10:05:00'),
-- Feb 2026 orders (mysql-bin.000002), including status progression for 1016 & 1018
(1014, 'ORD-2026-1014', 1,   1, 'online',  'completed', '2026-02-03', '2026-02-03 10:05:00', '2026-02-03 16:30:00', '2026-02-05 09:40:00', 30000,  300000, 13930000, '2026-02-05 09:40:00', 'mysql-bin.000002', 500, 200000500, '2026-02-05 09:40:00', NULL, '2026-02-05 09:45:00'),
(1015, 'ORD-2026-1015', 2,   2, 'online',  'completed', '2026-02-06', '2026-02-06 12:10:00', '2026-02-06 18:00:00', '2026-02-08 11:00:00', 30000,  400000, 33530000, '2026-02-08 11:00:00', 'mysql-bin.000002', 510, 200000510, '2026-02-08 11:00:00', NULL, '2026-02-08 11:05:00'),
(1016, 'ORD-2026-1016', 3,   2, 'online',  'pending',   '2026-02-09', NULL,                  NULL,                  NULL,                  30000,       0,  7110000, '2026-02-09 09:00:00', 'mysql-bin.000002', 520, 200000520, '2026-02-09 09:00:00', NULL, '2026-02-09 09:05:00'),
(1016, 'ORD-2026-1016', 3,   2, 'online',  'paid',      '2026-02-09', '2026-02-09 10:15:00', NULL,                  NULL,                  30000,       0,  7110000, '2026-02-09 10:15:00', 'mysql-bin.000002', 525, 200000525, '2026-02-09 10:15:00', NULL, '2026-02-09 10:20:00'),
(1016, 'ORD-2026-1016', 3,   2, 'online',  'completed', '2026-02-09', '2026-02-09 10:15:00', '2026-02-10 08:30:00', '2026-02-12 14:10:00', 30000,       0,  7110000, '2026-02-12 14:10:00', 'mysql-bin.000002', 530, 200000530, '2026-02-12 14:10:00', NULL, '2026-02-12 14:15:00'),
(1017, 'ORD-2026-1017', 4,   1, 'b2b',     'completed', '2026-02-11', '2026-02-11 11:00:00', '2026-02-12 09:00:00', '2026-02-13 15:00:00',     0, 1000000, 66800000, '2026-02-13 15:00:00', 'mysql-bin.000002', 540, 200000540, '2026-02-13 15:00:00', NULL, '2026-02-13 15:05:00'),
(1018, 'ORD-2026-1018', 13,  4, 'online',  'shipped',   '2026-02-14', '2026-02-14 09:20:00', '2026-02-15 10:00:00', NULL,                  25000,       0,  8015000, '2026-02-15 10:00:00', 'mysql-bin.000002', 550, 200000550, '2026-02-15 10:00:00', NULL, '2026-02-15 10:05:00'),
(1019, 'ORD-2026-1019', 14,  3, 'store',   'completed', '2026-02-17', '2026-02-17 16:30:00', '2026-02-17 16:35:00', '2026-02-17 16:35:00',     0,  200000, 30790000, '2026-02-17 16:35:00', 'mysql-bin.000002', 560, 200000560, '2026-02-17 16:35:00', NULL, '2026-02-17 16:40:00'),
(1020, 'ORD-2026-1020', 6,   2, 'online',  'completed', '2026-02-19', '2026-02-19 13:00:00', '2026-02-19 17:30:00', '2026-02-21 10:00:00', 30000,  100000,  6920000, '2026-02-21 10:00:00', 'mysql-bin.000002', 570, 200000570, '2026-02-21 10:00:00', NULL, '2026-02-21 10:05:00'),
(1021, 'ORD-2026-1021', 7,   1, 'store',   'completed', '2026-02-21', '2026-02-21 15:00:00', '2026-02-21 15:05:00', '2026-02-21 15:05:00',     0,       0, 14200000, '2026-02-21 15:05:00', 'mysql-bin.000002', 580, 200000580, '2026-02-21 15:05:00', NULL, '2026-02-21 15:10:00'),
(1022, 'ORD-2026-1022', 8,   2, 'b2b',     'completed', '2026-02-23', '2026-02-23 11:30:00', '2026-02-24 08:00:00', '2026-02-25 14:00:00',     0, 2500000, 81300000, '2026-02-25 14:00:00', 'mysql-bin.000002', 590, 200000590, '2026-02-25 14:00:00', NULL, '2026-02-25 14:05:00'),
-- Second orphan customer_id=999 order
(1023, 'ORD-2026-1023', 999, 3, 'online',  'paid',      '2026-02-26', '2026-02-26 10:00:00', NULL,                  NULL,                  30000,       0,  4620000, '2026-02-26 10:00:00', 'mysql-bin.000002', 600, 200000600, '2026-02-26 10:00:00', NULL, '2026-02-26 10:05:00'),
(1024, 'ORD-2026-1024', 10,  3, 'online',  'completed', '2026-02-27', '2026-02-27 09:45:00', '2026-02-27 16:00:00', '2026-03-01 11:30:00', 35000,  150000, 29875000, '2026-03-01 11:30:00', 'mysql-bin.000002', 610, 200000610, '2026-03-01 11:30:00', NULL, '2026-03-01 11:35:00'),
(1025, 'ORD-2026-1025', 12,  2, 'store',   'completed', '2026-02-28', '2026-02-28 17:10:00', '2026-02-28 17:15:00', '2026-02-28 17:15:00',     0,       0,  8680000, '2026-02-28 17:15:00', 'mysql-bin.000002', 620, 200000620, '2026-02-28 17:15:00', NULL, '2026-02-28 17:20:00');

-- ----------------------------------------------------------------------------
-- 6. raw_cdc.raw_order_items (Chi tiết đơn hàng — Fact grain + orphan product_id=9999 + soft delete)
-- ----------------------------------------------------------------------------
DROP TABLE IF EXISTS raw_cdc.raw_order_items CASCADE;
CREATE TABLE raw_cdc.raw_order_items (
    order_item_id          INTEGER NOT NULL,
    order_id               INTEGER NOT NULL,
    product_id             INTEGER NOT NULL,
    quantity               INTEGER NOT NULL,
    unit_price             NUMERIC(14, 2) NOT NULL,
    discount_amount        NUMERIC(14, 2) NOT NULL DEFAULT 0,
    line_total             NUMERIC(14, 2) NOT NULL,
    updated_at             TIMESTAMP WITHOUT TIME ZONE NOT NULL,
    _ab_cdc_log_file       TEXT NOT NULL,
    _ab_cdc_log_pos        BIGINT NOT NULL,
    _ab_cdc_cursor         BIGINT NOT NULL,
    _ab_cdc_updated_at     TIMESTAMP WITHOUT TIME ZONE NOT NULL,
    _ab_cdc_deleted_at     TIMESTAMP WITHOUT TIME ZONE,
    _airbyte_extracted_at  TIMESTAMP WITHOUT TIME ZONE NOT NULL
);

INSERT INTO raw_cdc.raw_order_items VALUES
-- Wave 1 items (mysql-bin.000001)
(10001, 1001, 101, 1, 41900000, 500000, 41400000, '2026-01-05 09:05:00', 'mysql-bin.000001', 700, 100000700, '2026-01-05 09:05:00', NULL, '2026-01-05 09:10:00'),
(10002, 1002, 102, 1, 35900000, 200000, 35700000, '2026-01-06 10:55:00', 'mysql-bin.000001', 710, 100000710, '2026-01-06 10:55:00', NULL, '2026-01-06 11:00:00'),
(10003, 1003, 108, 1,  8490000,      0,  8490000, '2026-01-08 15:15:00', 'mysql-bin.000001', 720, 100000720, '2026-01-08 15:15:00', NULL, '2026-01-08 15:20:00'),
(10004, 1004, 101, 2, 41900000,1500000, 82300000, '2026-01-10 09:50:00', 'mysql-bin.000001', 730, 100000730, '2026-01-10 09:50:00', NULL, '2026-01-10 09:55:00'),
(10005, 1004, 110, 1, 14200000, 400000, 13800000, '2026-01-10 09:50:00', 'mysql-bin.000001', 735, 100000735, '2026-01-10 09:50:00', NULL, '2026-01-10 09:55:00'),
(10006, 1005, 105, 1, 29990000, 100000, 29890000, '2026-01-12 13:10:00', 'mysql-bin.000001', 740, 100000740, '2026-01-12 13:10:00', NULL, '2026-01-12 13:15:00'),
(10007, 1006, 109, 1,  6190000,      0,  6190000, '2026-01-14 18:00:00', 'mysql-bin.000001', 750, 100000750, '2026-01-14 18:00:00', NULL, '2026-01-14 18:05:00'),
(10008, 1007, 104, 1, 30990000, 300000, 30690000, '2026-01-16 08:35:00', 'mysql-bin.000001', 760, 100000760, '2026-01-16 08:35:00', NULL, '2026-01-16 08:40:00'),
(10009, 1008, 103, 2, 34500000,1000000, 68000000, '2026-01-18 14:00:00', 'mysql-bin.000001', 770, 100000770, '2026-01-18 14:00:00', NULL, '2026-01-18 14:05:00'),
(10010, 1008, 107, 2,  4590000, 500000,  8680000, '2026-01-18 14:00:00', 'mysql-bin.000001', 775, 100000775, '2026-01-18 14:00:00', NULL, '2026-01-18 14:05:00'),
(10011, 1009, 106, 1,  2490000,      0,  2490000, '2026-01-20 10:10:00', 'mysql-bin.000001', 780, 100000780, '2026-01-20 10:10:00', NULL, '2026-01-20 10:15:00'),
(10012, 1009, 107, 1,  4590000,      0,  4590000, '2026-01-20 10:10:00', 'mysql-bin.000001', 785, 100000785, '2026-01-20 10:10:00', NULL, '2026-01-20 10:15:00'),
(10013, 1010, 110, 1, 14200000, 200000, 14000000, '2026-01-22 14:25:00', 'mysql-bin.000001', 790, 100000790, '2026-01-22 14:25:00', NULL, '2026-01-22 14:30:00'),
(10014, 1011, 111, 1,  6990000,      0,  6990000, '2026-01-25 16:05:00', 'mysql-bin.000001', 800, 100000800, '2026-01-25 16:05:00', NULL, '2026-01-25 16:10:00'),
(10015, 1012, 103, 1, 34500000, 500000, 34000000, '2026-01-28 11:40:00', 'mysql-bin.000001', 810, 100000810, '2026-01-28 11:40:00', NULL, '2026-01-28 11:45:00'),
(10016, 1013, 108, 1,  8490000,      0,  8490000, '2026-01-30 08:55:00', 'mysql-bin.000001', 820, 100000820, '2026-01-30 08:55:00', NULL, '2026-01-30 09:00:00'),
-- Wave 1b items (mysql-bin.000002), including orphan product_id=9999, qty update, soft delete
(10017, 1014, 110, 1, 14200000, 300000, 13900000, '2026-02-03 10:00:00', 'mysql-bin.000002', 700, 200000700, '2026-02-03 10:00:00', NULL, '2026-02-03 10:05:00'),
(10018, 1015, 102, 1, 33900000, 400000, 33500000, '2026-02-06 12:05:00', 'mysql-bin.000002', 710, 200000710, '2026-02-06 12:05:00', NULL, '2026-02-06 12:10:00'),
(10019, 1016, 106, 1,  2490000,      0,  2490000, '2026-02-09 08:55:00', 'mysql-bin.000002', 720, 200000720, '2026-02-09 08:55:00', NULL, '2026-02-09 09:00:00'),
(10020, 1016, 107, 1,  4590000,      0,  4590000, '2026-02-09 08:55:00', 'mysql-bin.000002', 725, 200000725, '2026-02-09 08:55:00', NULL, '2026-02-09 09:00:00'),
(10021, 1017, 102, 2, 33900000,1000000, 66800000, '2026-02-11 10:50:00', 'mysql-bin.000002', 730, 200000730, '2026-02-11 10:50:00', NULL, '2026-02-11 10:55:00'),
(10022, 1018, 108, 1,  7990000,      0,  7990000, '2026-02-14 09:15:00', 'mysql-bin.000002', 740, 200000740, '2026-02-14 09:15:00', NULL, '2026-02-14 09:20:00'),
(10023, 1019, 104, 1, 30990000, 200000, 30790000, '2026-02-17 16:25:00', 'mysql-bin.000002', 750, 200000750, '2026-02-17 16:25:00', NULL, '2026-02-17 16:30:00'),
(10024, 1020, 111, 1,  6990000, 100000,  6890000, '2026-02-19 12:55:00', 'mysql-bin.000002', 760, 200000760, '2026-02-19 12:55:00', NULL, '2026-02-19 13:00:00'),
(10025, 1021, 110, 1, 14200000,      0, 14200000, '2026-02-21 14:55:00', 'mysql-bin.000002', 770, 200000770, '2026-02-21 14:55:00', NULL, '2026-02-21 15:00:00'),
(10026, 1022, 101, 2, 41900000,2500000, 81300000, '2026-02-23 11:20:00', 'mysql-bin.000002', 780, 200000780, '2026-02-23 11:20:00', NULL, '2026-02-23 11:25:00'),
-- Orphan product_id=9999 (tests dim_products Unknown Member SK = -1)
(10027, 1023, 9999,1,  4590000,      0,  4590000, '2026-02-26 09:55:00', 'mysql-bin.000002', 790, 200000790, '2026-02-26 09:55:00', NULL, '2026-02-26 10:00:00'),
(10028, 1024, 105, 1, 29990000, 150000, 29840000, '2026-02-27 09:40:00', 'mysql-bin.000002', 800, 200000800, '2026-02-27 09:40:00', NULL, '2026-02-27 09:45:00'),
(10029, 1025, 106, 1,  2490000,      0,  2490000, '2026-02-28 17:00:00', 'mysql-bin.000002', 810, 200000810, '2026-02-28 17:00:00', NULL, '2026-02-28 17:05:00'),
(10030, 1025, 109, 1,  6190000,      0,  6190000, '2026-02-28 17:00:00', 'mysql-bin.000002', 815, 200000815, '2026-02-28 17:00:00', NULL, '2026-02-28 17:05:00'),
-- CDC update + soft-delete on order_item_id=10007 (cancelled order item)
(10007, 1006, 109, 1,  6190000,      0,  6190000, '2026-02-28 18:00:00', 'mysql-bin.000002', 820, 200000820, '2026-02-28 18:00:00', '2026-02-28 18:00:00', '2026-02-28 18:05:00');

-- ----------------------------------------------------------------------------
-- 7. raw_cdc.raw_payments (Giao dịch thanh toán — đa phương thức + hoàn tiền)
-- ----------------------------------------------------------------------------
DROP TABLE IF EXISTS raw_cdc.raw_payments CASCADE;
CREATE TABLE raw_cdc.raw_payments (
    payment_id             INTEGER NOT NULL,
    order_id               INTEGER NOT NULL,
    payment_method         VARCHAR(30) NOT NULL,
    payment_status         VARCHAR(25) NOT NULL,
    paid_amount            NUMERIC(14, 2) NOT NULL,
    gateway_fee            NUMERIC(12, 2) NOT NULL DEFAULT 0,
    paid_at                TIMESTAMP WITHOUT TIME ZONE NOT NULL,
    updated_at             TIMESTAMP WITHOUT TIME ZONE NOT NULL,
    _ab_cdc_log_file       TEXT NOT NULL,
    _ab_cdc_log_pos        BIGINT NOT NULL,
    _ab_cdc_cursor         BIGINT NOT NULL,
    _ab_cdc_updated_at     TIMESTAMP WITHOUT TIME ZONE NOT NULL,
    _ab_cdc_deleted_at     TIMESTAMP WITHOUT TIME ZONE,
    _airbyte_extracted_at  TIMESTAMP WITHOUT TIME ZONE NOT NULL
);

INSERT INTO raw_cdc.raw_payments VALUES
(5001, 1001, 'credit_card',   'captured', 41430000, 621450, '2026-01-05 09:10:00', '2026-01-05 09:10:00', 'mysql-bin.000001', 900, 100000900, '2026-01-05 09:10:00', NULL, '2026-01-05 09:15:00'),
(5002, 1002, 'bank_transfer', 'captured', 35700000,      0, '2026-01-06 11:00:00', '2026-01-06 11:00:00', 'mysql-bin.000001', 910, 100000910, '2026-01-06 11:00:00', NULL, '2026-01-06 11:05:00'),
(5003, 1003, 'ewallet',       'captured',  8525000,  85250, '2026-01-08 15:20:00', '2026-01-08 15:20:00', 'mysql-bin.000001', 920, 100000920, '2026-01-08 15:20:00', NULL, '2026-01-08 15:25:00'),
(5004, 1004, 'bank_transfer', 'captured', 96100000,      0, '2026-01-10 10:00:00', '2026-01-10 10:00:00', 'mysql-bin.000001', 930, 100000930, '2026-01-10 10:00:00', NULL, '2026-01-10 10:05:00'),
(5005, 1005, 'cash',          'captured', 29890000,      0, '2026-01-12 13:15:00', '2026-01-12 13:15:00', 'mysql-bin.000001', 940, 100000940, '2026-01-12 13:15:00', NULL, '2026-01-12 13:20:00'),
(5006, 1006, 'ewallet',       'refunded',  6220000,      0, '2026-01-14 18:10:00', '2026-01-14 19:05:00', 'mysql-bin.000001', 950, 100000950, '2026-01-14 19:05:00', NULL, '2026-01-14 19:10:00'),
(5007, 1007, 'credit_card',   'captured', 30715000, 460725, '2026-01-16 08:40:00', '2026-01-16 08:40:00', 'mysql-bin.000001', 960, 100000960, '2026-01-16 08:40:00', NULL, '2026-01-16 08:45:00'),
(5008, 1008, 'bank_transfer', 'captured', 75600000,      0, '2026-01-19 09:00:00', '2026-01-19 09:00:00', 'mysql-bin.000001', 970, 100000970, '2026-01-19 09:00:00', NULL, '2026-01-19 09:05:00'),
(5009, 1009, 'cash',          'captured',  7080000,      0, '2026-01-20 10:15:00', '2026-01-20 10:15:00', 'mysql-bin.000001', 980, 100000980, '2026-01-20 10:15:00', NULL, '2026-01-20 10:20:00'),
(5010, 1010, 'credit_card',   'captured', 14040000, 210600, '2026-01-22 14:30:00', '2026-01-22 14:30:00', 'mysql-bin.000001', 990, 100000990, '2026-01-22 14:30:00', NULL, '2026-01-22 14:35:00'),
(5011, 1011, 'ewallet',       'captured',  7015000,  70150, '2026-01-25 16:10:00', '2026-01-25 16:10:00', 'mysql-bin.000001',1000, 100001000, '2026-01-25 16:10:00', NULL, '2026-01-25 16:15:00'),
(5012, 1012, 'bank_transfer', 'captured', 34000000,      0, '2026-01-28 11:45:00', '2026-01-28 11:45:00', 'mysql-bin.000001',1010, 100001010, '2026-01-28 11:45:00', NULL, '2026-01-28 11:50:00'),
(5013, 1013, 'credit_card',   'captured',  8520000, 127800, '2026-01-30 09:00:00', '2026-01-30 09:00:00', 'mysql-bin.000001',1020, 100001020, '2026-01-30 09:00:00', NULL, '2026-01-30 09:05:00'),
(5014, 1014, 'credit_card',   'captured', 13930000, 208950, '2026-02-03 10:05:00', '2026-02-03 10:05:00', 'mysql-bin.000002', 900, 200000900, '2026-02-03 10:05:00', NULL, '2026-02-03 10:10:00'),
(5015, 1015, 'bank_transfer', 'captured', 33530000,      0, '2026-02-06 12:10:00', '2026-02-06 12:10:00', 'mysql-bin.000002', 910, 200000910, '2026-02-06 12:10:00', NULL, '2026-02-06 12:15:00'),
(5016, 1016, 'ewallet',       'captured',  7110000,  71100, '2026-02-09 10:15:00', '2026-02-09 10:15:00', 'mysql-bin.000002', 920, 200000920, '2026-02-09 10:15:00', NULL, '2026-02-09 10:20:00'),
(5017, 1017, 'bank_transfer', 'captured', 66800000,      0, '2026-02-11 11:00:00', '2026-02-11 11:00:00', 'mysql-bin.000002', 930, 200000930, '2026-02-11 11:00:00', NULL, '2026-02-11 11:05:00'),
(5018, 1018, 'credit_card',   'captured',  8015000, 120225, '2026-02-14 09:20:00', '2026-02-14 09:20:00', 'mysql-bin.000002', 940, 200000940, '2026-02-14 09:20:00', NULL, '2026-02-14 09:25:00'),
(5019, 1019, 'cash',          'captured', 30790000,      0, '2026-02-17 16:30:00', '2026-02-17 16:30:00', 'mysql-bin.000002', 950, 200000950, '2026-02-17 16:30:00', NULL, '2026-02-17 16:35:00'),
(5020, 1020, 'ewallet',       'captured',  6920000,  69200, '2026-02-19 13:00:00', '2026-02-19 13:00:00', 'mysql-bin.000002', 960, 200000960, '2026-02-19 13:00:00', NULL, '2026-02-19 13:05:00'),
(5021, 1021, 'bank_transfer', 'captured', 14200000,      0, '2026-02-21 15:00:00', '2026-02-21 15:00:00', 'mysql-bin.000002', 970, 200000970, '2026-02-21 15:00:00', NULL, '2026-02-21 15:05:00'),
(5022, 1022, 'bank_transfer', 'captured', 40000000,      0, '2026-02-23 11:30:00', '2026-02-23 11:30:00', 'mysql-bin.000002', 980, 200000980, '2026-02-23 11:30:00', NULL, '2026-02-23 11:35:00'),
(5023, 1022, 'bank_transfer', 'captured', 41300000,      0, '2026-02-24 10:00:00', '2026-02-24 10:00:00', 'mysql-bin.000002', 985, 200000985, '2026-02-24 10:00:00', NULL, '2026-02-24 10:05:00'),
(5024, 1023, 'ewallet',       'captured',  4620000,  46200, '2026-02-26 10:00:00', '2026-02-26 10:00:00', 'mysql-bin.000002', 990, 200000990, '2026-02-26 10:00:00', NULL, '2026-02-26 10:05:00'),
(5025, 1024, 'credit_card',   'captured', 29875000, 448125, '2026-02-27 09:45:00', '2026-02-27 09:45:00', 'mysql-bin.000002',1000, 200001000, '2026-02-27 09:45:00', NULL, '2026-02-27 09:50:00'),
(5026, 1025, 'cash',          'captured',  8680000,      0, '2026-02-28 17:10:00', '2026-02-28 17:10:00', 'mysql-bin.000002',1010, 200001010, '2026-02-28 17:10:00', NULL, '2026-02-28 17:15:00');
