import React from 'react';
import './TypingIndicator.css';

const TypingIndicator: React.FC = () => (
  <div className="typing-indicator" aria-label="SAP Copilot is thinking" role="status">
    <span className="typing-indicator__label">Thinking</span>
    <div className="typing-indicator__dots" aria-hidden="true">
      <span className="typing-indicator__dot" />
      <span className="typing-indicator__dot" />
      <span className="typing-indicator__dot" />
    </div>
  </div>
);

export default TypingIndicator;
