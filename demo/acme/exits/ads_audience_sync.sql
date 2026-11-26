-- exit: kind=reverse_etl
-- Nightly sync of high-value customers to the ads platform (hashed emails only).
SELECT
    email_hash,
    ltv
FROM mart.customer_ltv
WHERE ltv > 500;
