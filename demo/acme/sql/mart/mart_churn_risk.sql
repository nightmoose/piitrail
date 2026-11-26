-- Churn score per customer. Built for the retention team, so it keeps contact details.
CREATE TABLE mart.churn_risk AS
SELECT
    i.customer_id,
    i.email,
    i.first_name,
    l.ltv,
    CASE WHEN i.delinquent THEN 0.9
         WHEN l.order_count < 2 THEN 0.6
         ELSE 0.2 END AS churn_score
FROM int.customer_identity AS i
JOIN mart.customer_ltv AS l ON l.customer_id = i.customer_id;
