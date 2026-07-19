import React, { useEffect, useRef } from 'react';
import { Message } from '../../types';
import MessageBubble from '../MessageBubble/MessageBubble';
import TypingIndicator from '../TypingIndicator/TypingIndicator';
import './ChatWindow.css';

interface ChatWindowProps {
  messages: Message[];
  isTyping: boolean;
  onSuggestionClick: (text: string) => void;
}

const SUGGESTIONS = [
  'Show me the top sales orders',
  'What are the pending purchase orders?',
  'Check inventory levels',
  'Summarize today\'s transactions',
];

const ChatWindow: React.FC<ChatWindowProps> = ({ messages, isTyping, onSuggestionClick }) => {
  const bottomRef = useRef<HTMLDivElement>(null);

  // Auto-scroll to bottom on new messages
  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages, isTyping]);

  const isEmpty = messages.length === 0;

  return (
    <main className="chat-window" aria-label="Chat messages" aria-live="polite">
      {isEmpty && !isTyping ? (
        <div className="chat-window__empty">
          <div className="chat-window__empty-icon" aria-hidden="true">🤖</div>
          <div className="chat-window__empty-title">How can I help you today?</div>
          <div className="chat-window__empty-subtitle">
            Ask me anything about your SAP data — sales orders, purchase orders, inventory, and more.
          </div>
          <div className="chat-window__suggestions" role="list" aria-label="Suggested questions">
            {SUGGESTIONS.map((s) => (
              <button
                key={s}
                id={`suggestion-${s.substring(0, 20).replace(/\s+/g, '-').toLowerCase()}`}
                className="chat-window__suggestion-btn"
                onClick={() => onSuggestionClick(s)}
                role="listitem"
              >
                {s}
              </button>
            ))}
          </div>
        </div>
      ) : (
        <>
          {messages.map((msg) => (
            <MessageBubble key={msg.id} message={msg} />
          ))}

          {isTyping && (
            <div className="chat-window__typing">
              <div className="chat-window__typing-label" aria-hidden="true">SAP Copilot</div>
              <TypingIndicator />
            </div>
          )}
        </>
      )}
      <div ref={bottomRef} aria-hidden="true" />
    </main>
  );
};

export default ChatWindow;
