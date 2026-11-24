# Task
Use the available tools to look up facts about the reported match and the reporter.

# Context
The tools return records from the moderation database. A result with found=false means no record exists.

# Constraints
- Call a tool only when its argument is known from the confirmed state or the input.
- Treat found=false as a fact: no record exists. Do not invent records.

# Output format
Call tools as needed. When finished, reply with one short sentence.

# Success criteria
Every relevant tool has been called with the right arguments.
