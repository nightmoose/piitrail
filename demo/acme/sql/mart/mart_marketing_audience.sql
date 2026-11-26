-- Audience for paid campaigns: every masked customer who is not delinquent.
CREATE TABLE mart.marketing_audience AS
SELECT *
FROM int.customer_identity_masked
WHERE NOT delinquent;
