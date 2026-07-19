import React, { useRef, useState, KeyboardEvent } from 'react';
import LoadingSpinner from '../LoadingSpinner/LoadingSpinner';
import './ChatInput.css';

interface ChatInputProps {
  onSend: (message: string) => void;
  onClear: () => void;
  isLoading: boolean;
  hasMessages: boolean;
}

const ChatInput: React.FC<ChatInputProps> = ({ onSend, onClear, isLoading, hasMessages }) => {
  const [value, setValue] = useState('');
  const textareaRef = useRef<HTMLTextAreaElement>(null);

  const canSend = value.trim().length > 0 && !isLoading;

  const handleSend = () => {
    if (!canSend) return;
    onSend(value.trim());
    setValue('');
    // Reset textarea height
    if (textareaRef.current) {
      textareaRef.current.style.height = 'auto';
    }
  };

  const handleKeyDown = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      handleSend();
    }
  };

  const handleInput = () => {
    const el = textareaRef.current;
    if (!el) return;
    el.style.height = 'auto';
    el.style.height = `${Math.min(el.scrollHeight, 160)}px`;
  };

  return (
    <div className="chat-input">
      <form
        className="chat-input__form"
        onSubmit={(e) => { e.preventDefault(); handleSend(); }}
        aria-label="Chat input form"
      >
        <div className="chat-input__textarea-row">
          <textarea
            id="chat-textarea"
            ref={textareaRef}
            className="chat-input__textarea"
            placeholder="Ask me about your SAP data… (Enter to send, Shift+Enter for new line)"
            value={value}
            onChange={(e) => setValue(e.target.value)}
            onKeyDown={handleKeyDown}
            onInput={handleInput}
            disabled={isLoading}
            rows={2}
            aria-label="Chat message input"
            aria-multiline="true"
          />

          <div className="chat-input__actions">
            <button
              id="send-btn"
              type="submit"
              className="chat-input__send-btn"
              disabled={!canSend}
              aria-label="Send message"
            >
              {isLoading ? (
                <LoadingSpinner size="sm" />
              ) : (
                <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                  <line x1="22" y1="2" x2="11" y2="13" />
                  <polygon points="22 2 15 22 11 13 2 9 22 2" />
                </svg>
              )}
            </button>

            <button
              id="clear-btn"
              type="button"
              className="chat-input__clear-btn"
              onClick={onClear}
              disabled={!hasMessages || isLoading}
              aria-label="Clear chat"
            >
              <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                <polyline points="3 6 5 6 21 6" />
                <path d="M19 6l-1 14H6L5 6" />
                <path d="M10 11v6" />
                <path d="M14 11v6" />
                <path d="M9 6V4h6v2" />
              </svg>
            </button>
          </div>
        </div>

        <div className="chat-input__hint" aria-hidden="true">
          Enter to send · Shift+Enter for new line
        </div>
      </form>
    </div>
  );
};

export default ChatInput;
