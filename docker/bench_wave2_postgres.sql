-- Wave 2 Mutation Script (PostgreSQL) — tests SCD2 change, Soft Delete, & Late-Arriving Fact
-- Customer 1001 upgrades tier Silver -> Gold and moves city Ha Noi -> Ho Chi Minh
UPDATE enterprise_bench.customers
SET tier = 'Gold', city = 'Ho Chi Minh', updated_at = '2025-04-01 09:00:00+07'
WHERE customer_id = 1001;

-- Customer 1003 gets soft-deleted
UPDATE enterprise_bench.customers
SET deleted_at = '2025-04-01 10:00:00+07', updated_at = '2025-04-01 10:00:00+07'
WHERE customer_id = 1003;

-- Late-arriving contract line: event date is back in Dec 2024, arrived in April 2025!
INSERT INTO enterprise_bench.contract_lines VALUES
    ('HD-2024-LATE', 1, 1002, 'SKU-ERP', 20, 1150.0000, 1, 0.00, 'USD', '2024-12-20', '2025-04-01 11:00:00+07');
