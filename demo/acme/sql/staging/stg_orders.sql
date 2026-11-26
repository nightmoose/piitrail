-- Storefront orders. Column names come from the contract with spaces turned into underscores.
CREATE TABLE stg.orders AS
SELECT
    name                  AS order_name,
    lower(email)          AS email,
    total,
    financial_status,
    created_at
FROM raw.shopify_orders
WHERE financial_status <> 'voided';
