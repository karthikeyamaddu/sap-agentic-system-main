# EmailAgent Generation Prompt

Generate a professional enterprise email based on the following information.

Recipients: {{recipients}}
Subject hint: {{subject_hint}}
Sender context: {{sender_context}}

Content to communicate:
{{content}}

Additional instructions:
{{instructions}}

Rules:
- Use only the facts present in the content block above.
- Keep the subject line under 80 characters.
- Keep the body concise and scannable — use short paragraphs or bullet points where the content has multiple data points.
- Do not invent values, add assumptions, or pad the email with filler sentences.
- If the content contains numerical data (amounts, counts, order IDs), preserve them exactly.
- Maintain a formal, professional enterprise tone throughout.

Return only a JSON object with keys "subject" and "body".
