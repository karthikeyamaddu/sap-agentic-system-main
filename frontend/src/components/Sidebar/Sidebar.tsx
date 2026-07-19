import React from 'react';
import { NavLink } from 'react-router-dom';
import { Conversation } from '../../types';
import './Sidebar.css';

interface SidebarProps {
  conversations: Conversation[];
  activeConversationId: string | null;
  onSelectConversation: (id: string) => void;
  onNewChat: () => void;
}

const Sidebar: React.FC<SidebarProps> = ({
  conversations,
  activeConversationId,
  onSelectConversation,
  onNewChat,
}) => {
  return (
    <aside className="sidebar" aria-label="Sidebar navigation">
      {/* Brand */}
      <div className="sidebar__brand">
        <div className="sidebar__brand-logo">
          <div className="sidebar__brand-icon" aria-hidden="true">🤖</div>
          <div>
            <div className="sidebar__brand-title">SAP AI Copilot</div>
            <div className="sidebar__brand-subtitle">Enterprise Multi-Agent</div>
          </div>
        </div>
      </div>

      {/* New Chat */}
      <div className="sidebar__new-chat">
        <button
          id="new-chat-btn"
          className="sidebar__new-chat-btn"
          onClick={onNewChat}
          aria-label="Start a new chat"
        >
          <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
            <line x1="12" y1="5" x2="12" y2="19" />
            <line x1="5" y1="12" x2="19" y2="12" />
          </svg>
          New Chat
        </button>
      </div>

      {/* Conversation History */}
      <nav className="sidebar__history" aria-label="Chat history">
        <div className="sidebar__history-label">Recent Chats</div>
        {conversations.map((conv) => (
          <button
            key={conv.id}
            id={`conv-${conv.id}`}
            className={`sidebar__history-item${activeConversationId === conv.id ? ' active' : ''}`}
            onClick={() => onSelectConversation(conv.id)}
            title={conv.title}
          >
            <svg className="sidebar__history-item-icon" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
              <path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z" />
            </svg>
            <span className="sidebar__history-item-text">{conv.title}</span>
          </button>
        ))}
      </nav>

      {/* Footer */}
      <div className="sidebar__footer">
        <NavLink
          id="agents-nav-link"
          to="/agents"
          className={({ isActive }) => `sidebar__footer-item${isActive ? ' active' : ''}`}
          aria-label="View Agents"
        >
          <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
            <path d="M17 21v-2a4 4 0 0 0-4-4H5a4 4 0 0 0-4 4v2"></path>
            <circle cx="9" cy="7" r="4"></circle>
            <path d="M23 21v-2a4 4 0 0 0-3-3.87"></path>
            <path d="M16 3.13a4 4 0 0 1 0 7.75"></path>
          </svg>
          Agents
        </NavLink>
        <NavLink
          id="settings-nav-link"
          to="/settings"
          className={({ isActive }) => `sidebar__footer-item${isActive ? ' active' : ''}`}
          aria-label="Go to settings"
        >
          <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
            <circle cx="12" cy="12" r="3" />
            <path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 0 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 0 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 0 1-2.83-2.83l.06-.06A1.65 1.65 0 0 0 4.68 15a1.65 1.65 0 0 0-1.51-1H3a2 2 0 0 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 0 1 2.83-2.83l.06.06A1.65 1.65 0 0 0 9 4.68a1.65 1.65 0 0 0 1-1.51V3a2 2 0 0 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 0 1 2.83 2.83l-.06.06A1.65 1.65 0 0 0 19.4 9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 0 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z" />
          </svg>
          Settings
        </NavLink>
      </div>
    </aside>
  );
};

export default Sidebar;
