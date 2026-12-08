-- Dimfact V2 Realistic Business OLTP Test Database (MySQL 8.0)
-- Standard retail/e-commerce schema without proprietary CDC columns.

CREATE DATABASE IF NOT EXISTS shop_analytics;
CREATE DATABASE IF NOT EXISTS analytics_stg;
CREATE DATABASE IF NOT EXISTS analytics_dw;

GRANT ALL PRIVILEGES ON shop_analytics.* TO 'dimfact_v2'@'%';
GRANT ALL PRIVILEGES ON analytics_stg.* TO 'dimfact_v2'@'%';
GRANT ALL PRIVILEGES ON analytics_dw.* TO 'dimfact_v2'@'%';
FLUSH PRIVILEGES;

USE shop_analytics;

CREATE TABLE categories (
    category_id INT PRIMARY KEY AUTO_INCREMENT,
    CategoryName VARCHAR(100) NOT NULL,
    Department VARCHAR(80) NOT NULL,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE products (
    product_id INT PRIMARY KEY AUTO_INCREMENT,
    SKU VARCHAR(40) NOT NULL UNIQUE,
    ProductName VARCHAR(150) NOT NULL,
    category_id INT NOT NULL,
    unit_price DECIMAL(12, 2) NOT NULL,
    cost_price DECIMAL(12, 2) NOT NULL,
    is_active TINYINT(1) NOT NULL DEFAULT 1,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (category_id) REFERENCES categories(category_id)
);

CREATE TABLE customers (
    customer_id INT PRIMARY KEY AUTO_INCREMENT,
    FullName VARCHAR(120) NOT NULL,
    Email VARCHAR(150),
    City VARCHAR(80) NOT NULL,
    Segment VARCHAR(40) NOT NULL,
    signup_date DATE NOT NULL,
    updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE orders (
    order_id INT PRIMARY KEY AUTO_INCREMENT,
    customer_id INT NOT NULL,
    order_date DATE NOT NULL,
    status VARCHAR(30) NOT NULL,
    payment_method VARCHAR(40) NOT NULL,
    shipping_fee DECIMAL(10, 2) NOT NULL DEFAULT 0,
    updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (customer_id) REFERENCES customers(customer_id)
);

CREATE TABLE order_items (
    order_item_id INT PRIMARY KEY AUTO_INCREMENT,
    order_id INT NOT NULL,
    product_id INT NOT NULL,
    quantity INT NOT NULL,
    unit_price DECIMAL(12, 2) NOT NULL,
    discount_amount DECIMAL(12, 2) NOT NULL DEFAULT 0,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (order_id) REFERENCES orders(order_id),
    FOREIGN KEY (product_id) REFERENCES products(product_id)
);

INSERT INTO categories (category_id, CategoryName, Department, created_at) VALUES
    (1, 'Laptops', 'Electronics', '2024-01-05 09:00:00'),
    (2, 'Accessories', 'Electronics', '2024-01-05 09:05:00'),
    (3, 'Office Chairs', 'Furniture', '2024-01-06 10:00:00'),
    (4, 'Standing Desks', 'Furniture', '2024-01-06 10:15:00');

INSERT INTO products (product_id, SKU, ProductName, category_id, unit_price, cost_price, is_active, created_at, updated_at) VALUES
    (101, 'LAP-PRO-14', 'UltraBook Pro 14', 1, 1450.00, 1020.00, 1, '2024-01-10 08:00:00', '2025-01-15 09:00:00'),
    (102, 'LAP-AIR-13', 'SlimAir 13', 1, 980.00, 690.00, 1, '2024-01-10 08:05:00', '2025-01-15 09:00:00'),
    (103, 'ACC-MSE-01', 'Ergo Wireless Mouse', 2, 55.00, 22.00, 1, '2024-01-12 08:00:00', '2025-02-01 10:00:00'),
    (104, 'ACC-KBD-02', 'Mechanical Keyboard TKL', 2, 120.00, 58.00, 1, '2024-01-12 08:10:00', '2025-02-01 10:00:00'),
    (105, 'CHR-ERG-09', 'Mesh Ergo Chair X', 3, 390.00, 210.00, 1, '2024-02-01 09:00:00', '2025-02-10 11:00:00'),
    (106, 'DSK-STD-12', 'Dual-Motor Standing Desk', 4, 620.00, 350.00, 0, '2024-02-05 09:30:00', '2025-03-01 12:00:00');

INSERT INTO customers (customer_id, FullName, Email, City, Segment, signup_date, updated_at) VALUES
    (1, 'Nguyen Minh Anh', 'minhanh@example.com', 'Ho Chi Minh', 'Enterprise', '2024-01-15', '2025-01-10 08:30:00'),
    (2, 'Tran Quoc Bao', 'quocbao@example.com', 'Ha Noi', 'SMB', '2024-02-20', '2025-01-12 10:15:00'),
    (3, 'Le Thu Ha', NULL, 'Da Nang', 'Consumer', '2024-03-11', '2025-02-04 14:20:00'),
    (4, 'Pham Duc Huy', 'duchuy@example.com', 'Ho Chi Minh', 'SMB', '2024-05-02', '2025-02-18 09:45:00'),
    (5, 'Vo Khanh Linh', 'khanhlinh@example.com', 'Can Tho', 'Consumer', '2024-07-19', '2025-03-01 16:00:00'),
    (6, 'Dang Hoang Nam', 'hoangnam@example.com', 'Ha Noi', 'Enterprise', '2024-09-08', '2025-03-05 11:10:00');

INSERT INTO orders (order_id, customer_id, order_date, status, payment_method, shipping_fee, updated_at) VALUES
    (1001, 1, '2025-01-15', 'completed', 'bank_transfer', 0.00, '2025-01-16 10:00:00'),
    (1002, 2, '2025-01-20', 'completed', 'credit_card', 15.00, '2025-01-21 11:30:00'),
    (1003, 3, '2025-02-03', 'completed', 'e_wallet', 10.00, '2025-02-04 09:00:00'),
    (1004, 4, '2025-02-14', 'cancelled', 'credit_card', 15.00, '2025-02-15 15:00:00'),
    (1005, 1, '2025-02-25', 'completed', 'bank_transfer', 0.00, '2025-02-26 08:20:00'),
    (1006, 5, '2025-03-02', 'completed', 'cod', 20.00, '2025-03-03 14:40:00'),
    (1007, 6, '2025-03-08', 'pending', 'bank_transfer', 0.00, '2025-03-08 17:10:00'),
    (1008, 2, '2025-03-12', 'completed', 'credit_card', 10.00, '2025-03-13 12:00:00');

INSERT INTO order_items (order_item_id, order_id, product_id, quantity, unit_price, discount_amount, created_at) VALUES
    (5001, 1001, 101, 2, 1450.00, 100.00, '2025-01-15 10:01:00'),
    (5002, 1001, 103, 2, 55.00, 0.00, '2025-01-15 10:01:00'),
    (5003, 1002, 102, 1, 980.00, 50.00, '2025-01-20 14:15:00'),
    (5004, 1002, 104, 1, 120.00, 10.00, '2025-01-20 14:15:00'),
    (5005, 1003, 105, 1, 390.00, 20.00, '2025-02-03 09:20:00'),
    (5006, 1004, 106, 1, 620.00, 0.00, '2025-02-14 11:45:00'),
    (5007, 1005, 101, 3, 1450.00, 150.00, '2025-02-25 16:00:00'),
    (5008, 1005, 105, 3, 390.00, 60.00, '2025-02-25 16:00:00'),
    (5009, 1006, 103, 2, 55.00, 5.00, '2025-03-02 08:30:00'),
    (5010, 1006, 104, 1, 120.00, 0.00, '2025-03-02 08:30:00'),
    (5011, 1007, 102, 4, 980.00, 200.00, '2025-03-08 17:00:00'),
    (5012, 1008, 104, 2, 120.00, 15.00, '2025-03-12 13:10:00');
