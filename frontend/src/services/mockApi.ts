import axios from 'axios';
import type {
  ChatResponse,
  Conversation,
  ExecutionStep,
  LLMUsageRecord,
  Message,
  SAPCall,
  Settings,
  WorkflowStep,
} from '../types';

// ─── Helpers ──────────────────────────────────────────────────────────────────

const delay = (ms: number) => new Promise((res) => setTimeout(res, ms));

const uuid = () => Math.random().toString(36).substring(2, 10);

// ─── Mock Settings ────────────────────────────────────────────────────────────

let _settings: Settings = {
  provider: 'OpenAI',
  model: 'gpt-4o',
  temperature: 0.7,
  topP: 1.0,
  maxTokens: 2048,
};

// ─── Mock Conversation History ────────────────────────────────────────────────

const _history: Conversation[] = [
  {
    id: 'conv-1',
    title: 'Sales Order Analysis',
    messages: [],
    createdAt: new Date('2025-07-15T09:00:00'),
    updatedAt: new Date('2025-07-15T09:30:00'),
  },
  {
    id: 'conv-2',
    title: 'Purchase Order Review',
    messages: [],
    createdAt: new Date('2025-07-16T11:00:00'),
    updatedAt: new Date('2025-07-16T11:45:00'),
  },
  {
    id: 'conv-3',
    title: 'Inventory Check',
    messages: [],
    createdAt: new Date('2025-07-17T14:00:00'),
    updatedAt: new Date('2025-07-17T14:20:00'),
  },
];

// ─── Mock Execution Steps ─────────────────────────────────────────────────────

const mockExecutionSteps: ExecutionStep[] = [
  { id: 'step-1', name: 'Supervisor', status: 'completed' },
  { id: 'step-2', name: 'Planner', status: 'completed' },
  { id: 'step-3', name: 'SAP Agent', status: 'completed' },
  { id: 'step-4', name: 'Formatter', status: 'completed' },
];

// ─── Mock Workflow Steps ──────────────────────────────────────────────────────

const mockWorkflowSteps: WorkflowStep[] = [
  {
    id: 'wf-1',
    stepNumber: 1,
    title: 'Read Sales Orders',
    status: 'completed',
    description: 'Fetching sales orders from SAP S/4HANA via OData API',
  },
  {
    id: 'wf-2',
    stepNumber: 2,
    title: 'Find Highest Sales Order',
    status: 'completed',
    description: 'Identifying the highest value sales order by amount',
  },
  {
    id: 'wf-3',
    stepNumber: 3,
    title: 'Read Purchase Order',
    status: 'completed',
    description: 'Cross-referencing purchase order for the top customer',
  },
];

// ─── Mock SAP Calls ───────────────────────────────────────────────────────────

const mockSAPCalls: SAPCall[] = [
  {
    id: 'sap-1',
    endpoint: '/sap/opu/odata/sap/API_SALES_ORDER_SRV/A_SalesOrder',
    method: 'GET',
    statusCode: 200,
    latencyMs: 312,
    rowsReturned: 48,
    responseBody: {
      d: {
        results: [
          { SalesOrder: '4000001', NetAmount: '125000.00', Currency: 'USD' },
          { SalesOrder: '4000002', NetAmount: '87500.00', Currency: 'USD' },
        ],
      },
    },
  },
  {
    id: 'sap-2',
    endpoint: '/sap/opu/odata/sap/API_PURCHASEORDER_PROCESS_SRV/A_PurchaseOrder',
    method: 'GET',
    statusCode: 200,
    latencyMs: 198,
    rowsReturned: 1,
    responseBody: {
      d: {
        results: [{ PurchaseOrder: '4500000128', Supplier: 'VENDOR-001', NetAmount: '95000.00' }],
      },
    },
  },
];

// ─── Mock LLM Usage ───────────────────────────────────────────────────────────

const mockLLMUsage: LLMUsageRecord[] = [
  {
    id: 'llm-1',
    provider: _settings.provider,
    model: _settings.model,
    promptTokens: 512,
    completionTokens: 128,
    totalTokens: 640,
    latencyMs: 1420,
  },
  {
    id: 'llm-2',
    provider: _settings.provider,
    model: _settings.model,
    promptTokens: 780,
    completionTokens: 312,
    totalTokens: 1092,
    latencyMs: 2310,
  },
];

// ─── Mock Responses ───────────────────────────────────────────────────────────

const mockResponses: Record<string, string> = {
  default: `I've analyzed your request using the Enterprise SAP AI Copilot system.

## Summary

Here are the results from the SAP system:

| Sales Order | Customer | Net Amount | Currency |
|-------------|----------|------------|----------|
| 4000001     | CUST-001 | 125,000.00 | USD      |
| 4000002     | CUST-002 | 87,500.00  | USD      |
| 4000003     | CUST-003 | 64,200.00  | USD      |

The **highest sales order** is **4000001** with a net amount of **$125,000.00**.

### Related Purchase Order

\`\`\`json
{
  "PurchaseOrder": "4500000128",
  "Supplier": "VENDOR-001",
  "NetAmount": "95000.00",
  "Currency": "USD",
  "Status": "Approved"
}
\`\`\`

> All data retrieved via SAP S/4HANA OData APIs in real-time.`,

  sales: `## Sales Order Analysis

I queried the SAP Sales Order API and found the following:

### Top 3 Sales Orders by Value

| Rank | Order ID | Customer | Amount    |
|------|----------|----------|-----------|
| 1    | 4000001  | CUST-001 | $125,000  |
| 2    | 4000002  | CUST-002 | $87,500   |
| 3    | 4000003  | CUST-003 | $64,200   |

**Total Pipeline Value:** $276,700

The workflow executed successfully through all agent stages:
- ✅ Supervisor validated the query
- ✅ Planner decomposed into 3 steps
- ✅ SAP Agent executed 2 OData calls
- ✅ Formatter structured the response`,

  purchase: `## Purchase Order Status

Retrieved purchase order details from SAP MM module:

\`\`\`json
{
  "PurchaseOrder": "4500000128",
  "Supplier": "VENDOR-001",
  "SupplierName": "Tech Components GmbH",
  "NetAmount": 95000.00,
  "Currency": "USD",
  "Status": "Approved",
  "DeliveryDate": "2025-08-01",
  "Items": [
    { "Item": "10", "Material": "MAT-001", "Quantity": 100, "UoM": "EA" },
    { "Item": "20", "Material": "MAT-002", "Quantity": 50, "UoM": "EA" }
  ]
}
\`\`\`

The purchase order is **approved** and scheduled for delivery on **August 1, 2025**.`,
};

function pickMockResponse(userMessage: string): string {
  const lower = userMessage.toLowerCase();
  if (lower.includes('sales')) return mockResponses.sales;
  if (lower.includes('purchase')) return mockResponses.purchase;
  return mockResponses.default;
}

// ─── Public Mock API Functions ─────────────────────────────────────────────────

/**
 * Send a chat message and receive a mocked response.
 * Replace the body of this function with a real axios.post() call later.
 */
export async function sendMessage(
  userMessage: string,
  _conversationId?: string
): Promise<ChatResponse> {
  await delay(1800); // simulate network latency

  const assistantMessage: Message = {
    id: uuid(),
    role: 'assistant',
    content: pickMockResponse(userMessage),
    timestamp: new Date(),
  };

  return {
    message: assistantMessage,
    executionSteps: mockExecutionSteps,
    workflowSteps: mockWorkflowSteps,
    sapCalls: mockSAPCalls,
    llmCalls: [],
    llmUsage: mockLLMUsage.map((u) => ({ ...u, provider: _settings.provider, model: _settings.model })),
  };
}

/**
 * Load chat history.
 * Replace with: return (await axios.get('/api/conversations')).data
 */
export async function loadConversationHistory(): Promise<Conversation[]> {
  await delay(300);
  return [..._history];
}

/**
 * Get settings.
 * Replace with: return (await axios.get('/api/settings')).data
 */
export async function getSettings(): Promise<Settings> {
  await delay(200);
  return { ..._settings };
}

/**
 * Save settings.
 * Replace with: return (await axios.post('/api/settings', settings)).data
 */
export async function saveSettings(settings: Settings): Promise<Settings> {
  await delay(400);
  _settings = { ...settings };
  return { ..._settings };
}

// Export axios instance for future backend wiring
export const apiClient = axios.create({
  baseURL: import.meta.env.VITE_API_BASE_URL || 'http://localhost:8000',
  headers: { 'Content-Type': 'application/json' },
});
