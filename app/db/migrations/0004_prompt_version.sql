-- Which prompt wrote each model call (a short hash of the system prompt), so a score or a failure can be tied to it.
ALTER TABLE llm_calls ADD COLUMN prompt_version TEXT;
