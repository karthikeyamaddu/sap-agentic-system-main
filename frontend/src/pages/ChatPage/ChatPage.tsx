import React, { useCallback, useEffect, useRef, useState } from 'react';
import type {
  Conversation,
  ConnectionStatus,
  ExecutionStep,
  LLMProvider,
  LLMUsageRecord,
  Message,
  SAPCall,
  WorkflowStep,
  LLMCallTrace,
} from '../../types';
import {
  loadConversationHistory,
  getSettings,
  streamMessage,
  checkHealth,
} from '../../services/api';
import Sidebar from '../../components/Sidebar/Sidebar';
import Header from '../../components/Header/Header';
import ChatWindow from '../../components/ChatWindow/ChatWindow';
import ChatInput from '../../components/ChatInput/ChatInput';
import RightPanel from '../../components/RightPanel/RightPanel';
import './ChatPage.css';

const uuid = () => Math.random().toString(36).substring(2, 10);

const ChatPage: React.FC = () => {
  // ─── Conversations & Messages ────────────────────────────────────────────
  const [conversations, setConversations] = useState<Conversation[]>([]);
  const [activeConversationId, setActiveConversationId] = useState<string | null>(null);
  const [messages, setMessages] = useState<Message[]>([]);

  // ─── UI State ────────────────────────────────────────────────────────────
  const [isTyping, setIsTyping] = useState(false);
  const [isPanelOpen, setIsPanelOpen] = useState(true);

  // ─── Provider / Model / Connection ───────────────────────────────────────
  const [provider, setProvider] = useState<LLMProvider>('Google Gemini');
  const [model, setModel] = useState('gemini-2.5-flash');
  const [connectionStatus, setConnectionStatus] = useState<ConnectionStatus>('connecting');

  // ─── Right Panel Data ────────────────────────────────────────────────────
  const [executionSteps, setExecutionSteps] = useState<ExecutionStep[]>([]);
  const [workflowSteps, setWorkflowSteps] = useState<WorkflowStep[]>([]);
  const [sapCalls, setSAPCalls] = useState<SAPCall[]>([]);
  const [llmCalls, setLLMCalls] = useState<LLMCallTrace[]>([]);
  const [llmUsage, setLLMUsage] = useState<LLMUsageRecord[]>([]);

  const inputIsLoading = useRef(false);

  // ─── Initial Load ─────────────────────────────────────────────────────────
  useEffect(() => {
    // Load settings and check backend health in parallel
    Promise.all([
      loadConversationHistory(),
      getSettings(),
      checkHealth(),
    ]).then(([convs, settings, isHealthy]) => {
      setConversations(convs);
      setProvider(settings.provider || 'gemini');
      setModel(settings.model);
      setConnectionStatus(isHealthy ? 'connected' : 'disconnected');
    }).catch(() => {
      setConnectionStatus('disconnected');
    });
  }, []);

  // ─── Conversation Selection ───────────────────────────────────────────────
  const handleSelectConversation = (id: string) => {
    setActiveConversationId(id);
    const conv = conversations.find((c) => c.id === id);
    setMessages(conv?.messages ?? []);
    setExecutionSteps([]);
    setWorkflowSteps([]);
    setSAPCalls([]);
    setLLMUsage([]);
  };

  // ─── New Chat ─────────────────────────────────────────────────────────────
  const handleNewChat = useCallback(() => {
    const newConv: Conversation = {
      id: `conv-${uuid()}`,
      title: 'New Chat',
      messages: [],
      createdAt: new Date(),
      updatedAt: new Date(),
    };
    setConversations((prev) => [newConv, ...prev]);
    setActiveConversationId(newConv.id);
    setMessages([]);
    setExecutionSteps([]);
    setWorkflowSteps([]);
    setSAPCalls([]);
    setLLMUsage([]);
  }, []);

  // ─── Send Message ─────────────────────────────────────────────────────────
  const handleSend = useCallback(async (text: string) => {
    if (inputIsLoading.current) return;
    inputIsLoading.current = true;

    // Backend handles conversation creation if activeConversationId is null
    const convId = activeConversationId || undefined;

    const userMsg: Message = {
      id: uuid(),
      role: 'user',
      content: text,
      timestamp: new Date(),
    };

    setMessages((prev) => [...prev, userMsg]);
    setIsTyping(true);

    try {
      let lastResponse: any = null;
      let assistantMsgId = uuid();
      
      // Pre-add a loading message
      setMessages((prev) => [...prev, { id: assistantMsgId, role: 'assistant', content: '...', timestamp: new Date() }]);

      // Keep a constant reference to the original placeholder ID
      const initialPlaceholderId = assistantMsgId;

      await streamMessage(text, (partialResponse) => {
        lastResponse = partialResponse;
        
        // Update the assistant message in place
        // We match against either the original placeholder ID or the new backend ID
        // because React state updates might be batched/delayed.
        setMessages((prev) => prev.map(m => 
          (m.id === initialPlaceholderId || m.id === partialResponse.message.id) 
            ? partialResponse.message 
            : m
        ));
        
        setExecutionSteps(partialResponse.executionSteps);
        setWorkflowSteps(partialResponse.workflowSteps);
        setSAPCalls(partialResponse.sapCalls);
        setLLMCalls(partialResponse.llmCalls);
        setLLMUsage(partialResponse.llmUsage);
      }, convId);

      if (!lastResponse) throw new Error("No response received from stream");
      const response = lastResponse;

      // Refresh provider/model from LLM usage (reflects what backend actually used)
      if (response.llmUsage.length > 0) {
        const usage = response.llmUsage[0];
        setProvider(usage.provider);
        setModel(usage.model);
      }

      // If a new conversation was created on the backend, reload the history and set it active
      if (!convId && response.conversationId) {
        setActiveConversationId(response.conversationId);
        loadConversationHistory().then(setConversations);
      }

      // Update conversation title with the first message text
      setConversations((prev) =>
        prev.map((c) =>
          c.id === convId
            ? { ...c, title: text.substring(0, 35), updatedAt: new Date() }
            : c
        )
      );

      // Mark backend as connected after a successful call
      setConnectionStatus('connected');
    } catch (err) {
      console.error('[ChatPage] sendMessage error:', err);
      setConnectionStatus('disconnected');

      // Show an error bubble in the chat
      const errorMsg: Message = {
        id: uuid(),
        role: 'assistant',
        content: '**Connection error.** Could not reach the backend. Is the server running?\n\n```\npython scripts/run_backend.py\n```',
        timestamp: new Date(),
      };
      setMessages((prev) => [...prev, errorMsg]);
    } finally {
      setIsTyping(false);
      inputIsLoading.current = false;
    }
  }, [activeConversationId]);

  // ─── Clear Chat ───────────────────────────────────────────────────────────
  const handleClear = useCallback(() => {
    setMessages([]);
    setExecutionSteps([]);
    setWorkflowSteps([]);
    setSAPCalls([]);
    setLLMUsage([]);
  }, []);

  // ─── Suggestion Click ─────────────────────────────────────────────────────
  const handleSuggestionClick = useCallback((text: string) => {
    handleSend(text);
  }, [handleSend]);

  const chatTitle =
    activeConversationId
      ? conversations.find((c) => c.id === activeConversationId)?.title ?? 'Chat'
      : 'Enterprise SAP AI Copilot';

  return (
    <div className="chat-page">
      {/* Sidebar */}
      <Sidebar
        conversations={conversations}
        activeConversationId={activeConversationId}
        onSelectConversation={handleSelectConversation}
        onNewChat={handleNewChat}
      />

      {/* Main */}
      <div className="chat-page__main">
        {/* Header */}
        <Header
          title={chatTitle}
          provider={provider}
          model={model}
          connectionStatus={connectionStatus}
          isPanelOpen={isPanelOpen}
          onTogglePanel={() => setIsPanelOpen((p) => !p)}
        />

        {/* Body: chat + right panel */}
        <div className="chat-page__body">
          <div className="chat-page__center">
            <ChatWindow
              messages={messages}
              isTyping={isTyping}
              onSuggestionClick={handleSuggestionClick}
            />
            <ChatInput
              onSend={handleSend}
              onClear={handleClear}
              isLoading={isTyping}
              hasMessages={messages.length > 0}
            />
          </div>

          {/* Collapsible Right Panel */}
          <div
            className={`chat-page__right-panel${isPanelOpen ? ' chat-page__right-panel--open' : ' chat-page__right-panel--closed'}`}
          >
            {isPanelOpen && (
              <RightPanel
                executionSteps={executionSteps}
                workflowSteps={workflowSteps}
                sapCalls={sapCalls}
                llmCalls={llmCalls}
                llmUsage={llmUsage}
              />
            )}
          </div>
        </div>
      </div>
    </div>
  );
};

export default ChatPage;
