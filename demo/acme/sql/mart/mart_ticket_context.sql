-- Ticket plus who sent it, for support tooling.
CREATE TABLE mart.ticket_context AS
SELECT
    t.ticket_id,
    t.subject,
    t.body,
    t.email,
    t.priority,
    i.first_name,
    i.company
FROM stg.tickets AS t
LEFT JOIN int.customer_identity AS i ON i.email = t.email;
