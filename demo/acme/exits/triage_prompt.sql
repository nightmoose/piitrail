-- exit: kind=llm_prompt
-- Rows sent to the LLM that tags and routes new tickets.
SELECT
    ticket_id,
    subject,
    body_redacted,
    company
FROM mart.ticket_context_safe;
