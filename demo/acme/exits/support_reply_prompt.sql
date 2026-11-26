-- exit: kind=llm_prompt
-- Rows pasted into the LLM prompt that drafts support replies.
SELECT
    ticket_id,
    subject,
    body,
    first_name
FROM mart.ticket_context
WHERE priority IN ('high', 'urgent');
