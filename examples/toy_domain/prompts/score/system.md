# Task
Score how urgently a moderator should handle this report.

# Context
Priority P1 is most urgent and P4 least. The evidence score is 0 (none), 1 (weak), or 2 (strong).

# Constraints
- Base the evidence score only on the looked-up facts, not on the reporter's claim alone.
- If facts are missing, lower the evidence score instead of guessing.

# Output format
A JSON object that matches the provided schema.

# Success criteria
Priority and evidence score agree with the facts and the rubric.
