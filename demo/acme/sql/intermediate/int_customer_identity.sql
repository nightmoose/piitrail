-- One row per paying customer, enriched with CRM details. Holds raw PII.
CREATE TABLE int.customer_identity AS
WITH crm AS (
    SELECT email, first_name, last_name, phone, company
    FROM stg.contacts
)
SELECT
    c.customer_id,
    c.email,
    crm.first_name,
    crm.last_name,
    coalesce(c.phone, crm.phone) AS phone,
    crm.company,
    c.balance,
    c.delinquent
FROM stg.customers AS c
LEFT JOIN crm ON crm.email = c.email;
