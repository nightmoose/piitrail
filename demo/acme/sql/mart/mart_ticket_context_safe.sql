-- Same tickets with emails scrubbed from the body and the sender hashed.
CREATE TABLE mart.ticket_context_safe AS
SELECT
    ticket_id,
    subject,
    regexp_replace(body, '[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+', '[email]', 'g') AS body_redacted,
    sha256(email) AS sender_hash,
    priority,
    company
FROM mart.ticket_context;
