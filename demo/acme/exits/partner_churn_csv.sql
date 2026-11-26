-- exit: kind=csv_export
-- Weekly CSV sent to the win-back agency.
SELECT
    customer_id,
    email,
    first_name,
    churn_score
FROM mart.churn_risk
WHERE churn_score > 0.5;
