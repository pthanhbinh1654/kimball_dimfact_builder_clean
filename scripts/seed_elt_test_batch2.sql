-- ============================================================================
-- Dimfact Local ELT Test Database — Wave 2 Incremental CDC (mysql-bin.000003)
-- Run AFTER initial Staging -> Dim -> Fact dbt run to verify:
--   1. Incremental watermark progression in pipeline_state
--   2. SCD Type 2 auto-close old version + open new version (customer_id=1, product_id=101)
--   3. New customer + new orders + order 1018 status transition (shipped -> completed)
--   4. Soft-delete propagation (customer_id=11)
--
-- Usage:
--   Get-Content scripts\seed_elt_test_batch2.sql | docker exec -i dimfact_test_postgres psql -U dimfact_test -d dimfact_elt_test
-- ============================================================================

-- 1. Customer updates & new customer (mysql-bin.000003)
INSERT INTO raw_cdc.raw_customers VALUES
-- Customer 1 upgraded gold -> platinum (triggers SCD2 version 3)
(1,  'CUS-0001', 'Nguyễn Minh Tuấn',   'tuan.nm@example.com',  '0901-234-567', 'TP.HCM',  'platinum', 'B2C', '2025-03-12', '2026-03-05 09:00:00', 'mysql-bin.000003', 100, 300000100, '2026-03-05 09:00:00', NULL,                  '2026-03-05 09:05:00'),
-- Customer 11 soft-deleted
(11, 'CUS-0011', 'Ngô Thanh Hà',       'ha.nt@example.com',    '0917890123',   'Hà Nội',  'bronze',   'B2C', '2025-11-11', '2026-03-06 10:00:00', 'mysql-bin.000003', 110, 300000110, '2026-03-06 10:00:00', '2026-03-06 10:00:00', '2026-03-06 10:05:00'),
-- Brand-new customer 16
(16, 'CUS-0016', 'Phan Quốc Khánh',    'khanh.pq@example.com', '0933445566',   'Hà Nội',  'silver',   'B2C', '2026-03-04', '2026-03-04 11:00:00', 'mysql-bin.000003', 120, 300000120, '2026-03-04 11:00:00', NULL,                  '2026-03-04 11:05:00');

-- 2. Product price change (mysql-bin.000003)
INSERT INTO raw_cdc.raw_products VALUES
(101, 'SKU-LAP-001', 'ThinkPad X1 Carbon Gen 12', 10, 'Lenovo', 31500000, 39900000, 'active', '2026-03-05 08:30:00', 'mysql-bin.000003', 200, 300000200, '2026-03-05 08:30:00', NULL, '2026-03-05 08:35:00');

-- 3. Order 1018 delivered + 2 new March orders (mysql-bin.000003)
INSERT INTO raw_cdc.raw_orders VALUES
(1018, 'ORD-2026-1018', 13, 4, 'online', 'completed', '2026-02-14', '2026-02-14 09:20:00', '2026-02-15 10:00:00', '2026-03-02 15:30:00', 25000,      0,  8015000, '2026-03-02 15:30:00', 'mysql-bin.000003', 300, 300000300, '2026-03-02 15:30:00', NULL, '2026-03-02 15:35:00'),
(1026, 'ORD-2026-1026', 1,  2, 'online', 'completed', '2026-03-06', '2026-03-06 09:10:00', '2026-03-06 14:00:00', '2026-03-08 10:00:00', 30000, 500000, 39430000, '2026-03-08 10:00:00', 'mysql-bin.000003', 310, 300000310, '2026-03-08 10:00:00', NULL, '2026-03-08 10:05:00'),
(1027, 'ORD-2026-1027', 16, 1, 'store',  'completed', '2026-03-07', '2026-03-07 11:20:00', '2026-03-07 11:25:00', '2026-03-07 11:25:00',     0, 100000, 30890000, '2026-03-07 11:25:00', 'mysql-bin.000003', 320, 300000320, '2026-03-07 11:25:00', NULL, '2026-03-07 11:30:00');

-- 4. Order items & payments for new March orders
INSERT INTO raw_cdc.raw_order_items VALUES
(10031, 1026, 101, 1, 39900000, 500000, 39400000, '2026-03-06 09:05:00', 'mysql-bin.000003', 400, 300000400, '2026-03-06 09:05:00', NULL, '2026-03-06 09:10:00'),
(10032, 1027, 104, 1, 30990000, 100000, 30890000, '2026-03-07 11:15:00', 'mysql-bin.000003', 410, 300000410, '2026-03-07 11:15:00', NULL, '2026-03-07 11:20:00');

INSERT INTO raw_cdc.raw_payments VALUES
(5027, 1026, 'credit_card', 'captured', 39430000, 591450, '2026-03-06 09:10:00', '2026-03-06 09:10:00', 'mysql-bin.000003', 500, 300000500, '2026-03-06 09:10:00', NULL, '2026-03-06 09:15:00'),
(5028, 1027, 'ewallet',     'captured', 30890000, 308900, '2026-03-07 11:20:00', '2026-03-07 11:20:00', 'mysql-bin.000003', 510, 300000510, '2026-03-07 11:20:00', NULL, '2026-03-07 11:25:00');
