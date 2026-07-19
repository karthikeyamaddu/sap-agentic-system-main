/**
 * src/services/api.ts
 * ===================
 * Real Axios client for the Enterprise SAP AI Copilot backend.
 *
 * Replaces mockApi.ts once the backend is running.
 * Interface is identical to mockApi.ts so ChatPage.tsx needs
 * only a one-line import change.
 *
 * To switch back to mocks at any time, change the import in
 * ChatPage.tsx from './services/api' to './services/mockApi'.
 */

import axios from 'axios';
import type {
  ChatResponse,
  Conversation,
  ExecutionStep,
  LLMUsageRecord,
  Message,
  SAPCall,
  Settings,
  StepStatus,
  WorkflowStep,
} from '../types';

// ─── Axios instance ────────────────────────────────────────────────────────────

export const apiClient = axios.create({
  baseURL: import.meta.env.VITE_API_BASE_URL || 'http://localhost:8000',
  headers: { 'Content-Type': 'application/json' },
  timeout: 120_000, // 2 minutes — LLM calls can be slow
});

// ─── Helpers ───────────────────────────────────────────────────────────────────

const uuid = () => Math.random().toString(36).substring(2, 10);

// ─── Internal backend DTO types ─────────────────────────────────────────────────
// These mirror api/models.py exactly. They never leak into the UI layer.

interface BackendExecutionStep {
  id: string;
  name: string;
  status: string;
  details?: string;
}

interface BackendWorkflowStep {
  id: string;
  step_number: number;
  title: string;
  description: string;
  agent: string;
  status: string;
}

interface BackendSAPCall {
  id: string;
  endpoint: string;
  method: string;
  status_code: number;
  latency_ms: number;
  rows_returned: number;
  response_body: unknown;
}

interface BackendLLMUsage {
  provider: string;
  model: string;
  prompt_tokens: number;
  completion_tokens: number;
  total_tokens: number;
  latency_ms: number;
}

interface BackendLLMCallTrace {
  id: string;
  provider: string;
  model: string;
  system_prompt: string;
  user_prompt: string;
  response: string;
  prompt_tokens: number;
  completion_tokens: number;
  latency_ms: number;
  timestamp: number;
}

interface BackendExecution {
  pipeline: BackendExecutionStep[];
  workflow: BackendWorkflowStep[];
  sap_calls: BackendSAPCall[];
  llm_calls: BackendLLMCallTrace[];
}

interface BackendChatResponse {
  success: boolean;
  request_id: string;
  response: string;
  execution: BackendExecution;
  usage: BackendLLMUsage;
  duration_ms: number;
  conversation_id?: string;
  error?: string | null;
}

// ─── DTO → Frontend type mappers ──────────────────────────────────────────────

function mapPipelineStep(s: BackendExecutionStep): ExecutionStep {
  return {
    id: s.id,
    name: s.name,
    status: (s.status as StepStatus) || 'pending',
    details: s.details || undefined,
  };
}

function mapWorkflowStep(s: BackendWorkflowStep): WorkflowStep {
  return {
    id: s.id,
    stepNumber: s.step_number,
    title: s.title,
    status: (s.status as StepStatus) || 'completed',
    description: s.description || undefined,
  };
}

function mapSAPCall(c: BackendSAPCall): SAPCall {
  return {
    id: c.id || uuid(),
    endpoint: c.endpoint,
    method: (c.method as SAPCall['method']) || 'GET',
    statusCode: c.status_code,
    latencyMs: c.latency_ms,
    rowsReturned: c.rows_returned,
    responseBody: c.response_body as object | undefined,
  };
}

function mapLLMUsage(u: BackendLLMUsage): LLMUsageRecord {
  return {
    id: uuid(),
    provider: u.provider,
    model: u.model,
    promptTokens: u.prompt_tokens,
    completionTokens: u.completion_tokens,
    totalTokens: u.total_tokens,
    latencyMs: u.latency_ms,
  };
}

function mapLLMCallTrace(t: BackendLLMCallTrace): import('../types').LLMCallTrace {
  return {
    id: t.id,
    provider: t.provider,
    model: t.model,
    systemPrompt: t.system_prompt,
    userPrompt: t.user_prompt,
    response: t.response,
    promptTokens: t.prompt_tokens,
    completionTokens: t.completion_tokens,
    latencyMs: t.latency_ms,
    timestamp: t.timestamp,
  };
}

// ─── Stored settings (local — settings page writes here) ──────────────────────

let _settings: Settings = {
  provider: 'gemini',
  model: 'gemini-2.5-flash',
  temperature: 0.7,
  topP: 1.0,
  maxTokens: 2048,
};

// ─── Mock conversation history (preserved from mockApi) ───────────────────────
// The MemoryAgent will eventually supply this from the backend.

// ─── Public API ───────────────────────────────────────────────────────────────

/**
 * Stream a message from the backend via SSE.
 */
export async function streamMessage(
  userMessage: string,
  onUpdate: (partialResponse: ChatResponse) => void,
  conversationId?: string,
): Promise<void> {
  const payload = {
    message: userMessage,
    provider: _settings.provider.toLowerCase().replace(/\s+/g, ''),
    model: _settings.model,
    session_id: '',
    conversation_id: conversationId || '',
  };

  const response = await fetch('http://localhost:8000/chat/stream', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload)
  });

  if (!response.body) throw new Error('No response body');

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;

    buffer += decoder.decode(value, { stream: true });
    
    // Parse SSE format
    const lines = buffer.split('\n\n');
    buffer = lines.pop() || ''; // Keep the incomplete line in the buffer

    for (const chunk of lines) {
      if (chunk.startsWith('data: ')) {
        const dataStr = chunk.slice(6);
        if (dataStr === '[DONE]') return;
        
        try {
          const data = JSON.parse(dataStr) as BackendChatResponse;
          const assistantMessage: Message = {
            id: data.request_id || uuid(),
            role: 'assistant',
            content: data.success
              ? data.response
              : data.response || '**An error occurred. Please try again.**',
            timestamp: new Date(),
          };

          onUpdate({
            message: assistantMessage,
            executionSteps: (data.execution?.pipeline ?? []).map(mapPipelineStep),
            workflowSteps: (data.execution?.workflow ?? []).map(mapWorkflowStep),
            sapCalls: (data.execution?.sap_calls ?? []).map(mapSAPCall),
            llmCalls: (data.execution?.llm_calls ?? []).map(mapLLMCallTrace),
            llmUsage: data.usage ? [mapLLMUsage(data.usage)] : [],
            conversationId: data.conversation_id,
          });
        } catch (err) {
          console.error('Failed to parse SSE chunk', err);
        }
      }
    }
  }
}

/**
 * Load conversation history.
 * Backed by a local list until MemoryAgent is wired.
 */
export async function loadConversationHistory(): Promise<Conversation[]> {
  try {
    const { data } = await apiClient.get<any[]>('/conversations');
    // Map DTO to Frontend Conversation
    return data.map(conv => ({
      id: conv.id,
      title: conv.title,
      createdAt: new Date(conv.created_at),
      updatedAt: new Date(conv.updated_at),
      messages: (conv.messages || []).map((m: any) => ({
        id: m.id,
        role: m.role,
        content: m.content,
        timestamp: new Date(m.timestamp)
      }))
    }));
  } catch {
    return [];
  }
}

/**
 * Get current settings (stored locally).
 */
export async function getSettings(): Promise<Settings> {
  return { ..._settings };
}

/**
 * Save settings locally.
 * When the backend has a /settings endpoint, call it here.
 */
export async function saveSettings(settings: Settings): Promise<Settings> {
  _settings = { ...settings };
  return { ..._settings };
}

/**
 * Fetch available models for a provider from GET /models.
 */
export async function getModels(provider: string): Promise<string[]> {
  try {
    const { data } = await apiClient.get<{ models: string[] }>('/models', {
      params: { provider: provider.toLowerCase() },
    });
    return data.models ?? [];
  } catch {
    return [];
  }
}

/**
 * Fetch available provider names from GET /providers.
 */
export async function getProviders(): Promise<string[]> {
  try {
    const { data } = await apiClient.get<{ providers: string[] }>('/providers');
    return data.providers ?? [];
  } catch {
    return [];
  }
}

/**
 * Check backend health.
 */
export async function checkHealth(): Promise<boolean> {
  try {
    const { data } = await apiClient.get<{ status: string }>('/health');
    return data.status === 'ok';
  } catch {
    return false;
  }
}

/**
 * Fetch all available agents.
 */
export async function getAgents(): Promise<import('../types').Agent[]> {
  try {
    const { data } = await apiClient.get('/agents');
    return data.agents;
  } catch (error) {
    console.error('Failed to load agents:', error);
    return [];
  }
}
