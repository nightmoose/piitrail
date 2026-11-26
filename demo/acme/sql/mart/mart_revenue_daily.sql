-- Daily revenue. No personal data.
CREATE TABLE mart.revenue_daily AS
SELECT
    date_trunc('day', created_at) AS day,
    sum(total)                    AS revenue,
    count(*)                      AS orders
FROM stg.orders
GROUP BY 1;
