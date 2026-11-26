-- Lifetime value per customer, keyed by the hashed order email.
CREATE TABLE mart.customer_ltv AS
WITH o AS (
    SELECT
        sha256(email) AS email_hash,
        sum(total)    AS ltv,
        count(*)      AS order_count
    FROM stg.orders
    GROUP BY 1
)
SELECT
    m.customer_id,
    o.email_hash,
    m.company,
    o.ltv,
    o.order_count
FROM int.customer_identity_masked AS m
JOIN o ON o.email_hash = m.email_hash;
