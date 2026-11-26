-- The masked twin of int.customer_identity. Everything downstream of marketing should read this.
CREATE TABLE int.customer_identity_masked AS
SELECT
    customer_id,
    sha256(email)                           AS email_hash,
    left(first_name, 1) || '.'              AS first_initial,
    regexp_replace(phone, '[0-9]', '#', 'g') AS phone_masked,
    company,
    balance,
    delinquent
FROM int.customer_identity;
