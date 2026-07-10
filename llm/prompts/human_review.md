# HumanInLoopAgent Review Prompt

Generate an approval request summary for the following enterprise operation.

Operation title: {{title}}
Operation description: {{description}}
Requester: {{requester}}
Requested approver: {{approver}}
Risk context: {{risk_context}}

Operation payload:
{{payload}}

Additional context:
{{context}}

Instructions:
- Write a clear, professional approval summary that the human approver can read in under 30 seconds.
- Explain specifically WHY this operation requires human review.
- State the potential business impact if approved.
- State the potential business impact if rejected.
- Assign one of these risk levels: LOW, MEDIUM, HIGH, CRITICAL.
- Recommend one of these actions: APPROVE, REJECT, ESCALATE, PROCEED.
- Do NOT approve the operation in your response. Your role is evaluation only.
- Do NOT invent facts not present in the payload or context above.
- Keep the summary to 2–4 sentences maximum.

Return only a JSON object with keys:
"requires_approval", "risk_level", "reason", "recommended_action", "summary"
