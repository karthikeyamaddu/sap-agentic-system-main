# NotificationAgent Generation Prompt

Generate a notification for the following enterprise event.

Recipient: {{recipient}}
Channel: {{channel}}
Priority: {{priority}}
Event title: {{title}}
Event content:
{{content}}

Additional context: {{context}}

Instructions:
- Write a notification that a busy enterprise professional can read in under 15 seconds.
- Include all key facts (IDs, amounts, statuses) from the event content — do NOT summarise them away.
- The subject line should clearly identify the event type and priority.
- The body should be 2–4 sentences: what happened, what it means, and what action (if any) is needed.
- Match the tone to the channel: professional and formal for EMAIL, concise for SLACK/TEAMS, urgent for SMS/PUSH.
- Do NOT invent facts. Only use information present in the event content above.
- Do NOT include greetings or signatures unless the channel is EMAIL.

Return only a JSON object with keys:
"channel", "subject", "body", "priority", "metadata"
