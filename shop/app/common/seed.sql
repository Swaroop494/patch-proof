INSERT INTO products (sku, barcode, name, category, price_cents, active)
SELECT sku, '50' || lpad(row_number() OVER ()::text, 8, '0'), name, category, price_cents, active
FROM (VALUES
    ('CRD-001', 'Cotton Cord 10 m', 'cord', 650, true),
    ('CRD-002', 'Jute Twine 50 m', 'cord', 480, true),
    ('CRD-003', 'Sailor''s Knot Cord', 'cord', 1290, true),
    ('CRD-004', 'Waxed Linen Thread', 'cord', 890, true),
    ('WOL-001', 'Merino Wool Ball', 'wool', 1150, true),
    ('WOL-002', 'Recycled Wool Ball', 'wool', 790, true),
    ('WOL-003', 'Chunky Wool Ball', 'wool', 1150, true),
    ('WOL-004', '100% Alpaca Skein', 'wool', 2100, true),
    ('NDL-001', 'Bamboo Needles 4 mm', 'tools', 990, true),
    ('NDL-002', 'Bamboo Needles 6 mm', 'tools', 990, true),
    ('NDL-003', 'Steel Needles 4 mm', 'tools', 1390, true),
    ('HOK-001', 'Crochet Hook Set', 'tools', 2450, true),
    ('SCS-001', 'Fabric Scissors', 'tools', 3200, true),
    ('FAB-001', 'Linen Fabric 1 m', 'fabric', 1890, true),
    ('FAB-002', 'Cotton Poplin 1 m', 'fabric', 1150, true),
    ('FAB-003', 'Wool Felt Sheet', 'fabric', 350, true),
    ('FAB-004', 'Denim 1 m', 'fabric', 1650, true),
    ('BTN-001', 'Wooden Buttons', 'notions', 420, true),
    ('BTN-002', 'Brass Buttons', 'notions', 560, true),
    ('ZIP-001', 'Metal Zip 20 cm', 'notions', 310, true),
    ('ZIP-002', 'Metal Zip 40 cm', 'notions', 390, true),
    ('DYE-001', 'Indigo Dye Kit', 'dye', 2750, true),
    ('DYE-002', 'Madder Root Dye', 'dye', 1480, true),
    ('DYE-003', 'Discontinued Azo Dye', 'dye', 990, false)
) AS item (sku, name, category, price_cents, active)
ON CONFLICT (sku) DO NOTHING;

INSERT INTO stock (product_id, stock, low_stock_threshold)
SELECT id, CASE sku WHEN 'SCS-001' THEN 3 WHEN 'DYE-001' THEN 5 WHEN 'WOL-004' THEN 4 ELSE 40 END, 5
FROM products
WHERE sku ~ '^(CRD|WOL|NDL|HOK|SCS|FAB|BTN|ZIP|DYE)-00'
ON CONFLICT (product_id) DO NOTHING;

INSERT INTO coupons (code, percent_off, amount_off_cents, max_uses) VALUES
    ('WELCOME10', 10, NULL, 1000),
    ('LAUNCH20', 20, NULL, 3),
    ('FIVEOFF', NULL, 500, 1000),
    ('STUDIO50', NULL, 5000, 1000)
ON CONFLICT (code) DO NOTHING;
