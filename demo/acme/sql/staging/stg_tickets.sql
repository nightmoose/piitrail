-- Helpdesk tickets.
CREATE TABLE stg.tickets AS
SELECT
    ticket_id,
    lower(customer_email) AS email,
    subject,
    body,
    priority,
    created_at
FROM raw.support_tickets;
