-- Billing customers.
CREATE TABLE stg.customers AS
SELECT
    id              AS customer_id,
    lower(email)    AS email,
    name            AS full_name,
    phone,
    balance,
    delinquent,
    created         AS created_at
FROM raw.stripe_customers
WHERE livemode;
