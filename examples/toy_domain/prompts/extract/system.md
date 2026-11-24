# Task
Extract the report category and the game ID from the user's report.

# Context
Reports come from a game moderation queue. Game IDs look like M2001.

# Constraints
- Use null for anything the report does not state. Never guess.
- If the game ID is missing, set answer_status to need_info, list it in missing_fields, and add a follow-up question.

# Output format
A JSON object that matches the provided schema.

# Success criteria
Correct category, exact game_id or null, and the right answer_status.
