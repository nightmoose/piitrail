-- CRM contacts, cleaned.
CREATE TABLE stg.contacts AS
SELECT
    id                AS contact_id,
    lower(email)      AS email,
    firstname         AS first_name,
    lastname          AS last_name,
    phone,
    company,
    lifecyclestage    AS stage
FROM raw.hubspot_contacts
WHERE email IS NOT NULL;
