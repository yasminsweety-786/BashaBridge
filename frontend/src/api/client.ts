import type {
  AnalyticsResponse,
  AppointmentRecord,
  ComplaintRecord,
  DashboardStatsResponse,
  DemoOrderRecord,
  HealthResponse,
  ProcessPipelineResponse,
  RequestListResponse,
  STTMetadata,
  StructuredActionResponse,
  TranscribeOnlyResponse,
} from '../types/api';

const DEFAULT_BASE_URL = (import.meta.env.VITE_API_BASE_URL as string | undefined) || '';

const API_URL_STORAGE_KEY = 'bhashabridge_api_base_url';

export function getApiBaseUrl(): string {
  try {
    const stored = localStorage.getItem(API_URL_STORAGE_KEY);
    if (stored && stored.trim()) {
      return stored.trim().replace(/\/+$/, '');
    }
  } catch {
    // ignore storage errors
  }
  return DEFAULT_BASE_URL.replace(/\/+$/, '');
}

export function setApiBaseUrl(url: string): void {
  try {
    if (!url.trim()) {
      localStorage.removeItem(API_URL_STORAGE_KEY);
    } else {
      localStorage.setItem(API_URL_STORAGE_KEY, url.trim().replace(/\/+$/, ''));
    }
  } catch {
    // ignore
  }
}

export class ApiError extends Error {
  status: number;
  errorCode: string;
  details?: Record<string, unknown>;

  constructor(status: number, errorCode: string, message: string, details?: Record<string, unknown>) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.errorCode = errorCode;
    this.details = details;
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const base = getApiBaseUrl();
  const url = `${base}${path}`;
  let response: Response;
  try {
    response = await fetch(url, init);
  } catch (err) {
    throw new ApiError(
      0,
      'NETWORK_ERROR',
      `Could not reach the backend API (${url || '/api'}). Verify the FastAPI server is running.`
    );
  }

  let data: unknown = null;
  try {
    data = await response.json();
  } catch {
    data = null;
  }

  if (!response.ok) {
    const payload = (data as Record<string, unknown> | null) || {};
    const detail = (payload.detail as Record<string, unknown> | string | undefined);
    if (typeof detail === 'object' && detail !== null) {
      throw new ApiError(
        response.status,
        String(detail.error_code || 'API_ERROR'),
        String(detail.message || `Request failed with status ${response.status}`),
        detail.details as Record<string, unknown> | undefined
      );
    }
    throw new ApiError(
      response.status,
      String(payload.error_code || 'API_ERROR'),
      String(payload.message || (typeof detail === 'string' ? detail : `Request failed with status ${response.status}`))
    );
  }

  return data as T;
}

export const api = {
  getHealth(): Promise<HealthResponse> {
    return request('/api/health');
  },

  processText(params: {
    text: string;
    sessionId: string;
    useContext: boolean;
    sttMetadata?: STTMetadata | null;
  }): Promise<ProcessPipelineResponse> {
    return request('/api/requests/process-text', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        text: params.text,
        session_id: params.sessionId,
        use_context: params.useContext,
        stt_metadata: params.sttMetadata ?? undefined,
      }),
    });
  },

  transcribeAudio(params: {
    file: File;
    applyDenoise?: boolean;
    languageHint?: string;
  }): Promise<TranscribeOnlyResponse> {
    const form = new FormData();
    form.append('file', params.file);
    if (params.applyDenoise !== undefined) {
      form.append('apply_denoise', String(params.applyDenoise));
    }
    if (params.languageHint) {
      form.append('language_hint', params.languageHint);
    }
    return request('/api/audio/transcribe', {
      method: 'POST',
      body: form,
    });
  },

  processAudio(params: {
    file: File;
    sessionId: string;
    useContext: boolean;
    applyDenoise?: boolean;
    languageHint?: string;
  }): Promise<ProcessPipelineResponse> {
    const form = new FormData();
    form.append('file', params.file);
    form.append('session_id', params.sessionId);
    form.append('use_context', String(params.useContext));
    if (params.applyDenoise !== undefined) {
      form.append('apply_denoise', String(params.applyDenoise));
    }
    if (params.languageHint) {
      form.append('language_hint', params.languageHint);
    }
    return request('/api/requests/process-audio', {
      method: 'POST',
      body: form,
    });
  },

  listRequests(params?: {
    limit?: number;
    offset?: number;
    status?: string;
    intent?: string;
  }): Promise<RequestListResponse> {
    const q = new URLSearchParams();
    if (params?.limit) q.set('limit', String(params.limit));
    if (params?.offset) q.set('offset', String(params.offset));
    if (params?.status) q.set('status', params.status);
    if (params?.intent) q.set('intent', params.intent);
    const qs = q.toString();
    return request(`/api/requests${qs ? `?${qs}` : ''}`);
  },

  getRequest(requestId: string): Promise<StructuredActionResponse> {
    return request(`/api/requests/${encodeURIComponent(requestId)}`);
  },

  confirmRequest(
    requestId: string,
    params: {
      entities?: Record<string, string | number | null>;
      idempotencyKey?: string;
    }
  ): Promise<StructuredActionResponse> {
    return request(`/api/requests/${encodeURIComponent(requestId)}/confirm`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        entities: params.entities,
        idempotency_key: params.idempotencyKey,
        explicit_confirmation: true,
      }),
    });
  },

  clarifyRequest(
    requestId: string,
    params: {
      text?: string;
      entities?: Record<string, string | number | null>;
      sessionId?: string;
    }
  ): Promise<StructuredActionResponse> {
    return request(`/api/requests/${encodeURIComponent(requestId)}/clarify`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        text: params.text,
        entities: params.entities,
        session_id: params.sessionId,
      }),
    });
  },

  cancelRequest(requestId: string, reason?: string): Promise<StructuredActionResponse> {
    return request(`/api/requests/${encodeURIComponent(requestId)}/cancel`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ reason: reason || 'Cancelled by user.' }),
    });
  },

  getDashboardStats(): Promise<DashboardStatsResponse> {
    return request('/api/dashboard/stats');
  },

  getAnalytics(): Promise<AnalyticsResponse> {
    return request('/api/analytics');
  },

  getDemoOrders(): Promise<{ is_demo_data: boolean; disclaimer: string; orders: DemoOrderRecord[] }> {
    return request('/api/demo-orders');
  },

  getAppointments(): Promise<{ items: AppointmentRecord[] }> {
    return request('/api/records/appointments');
  },

  getComplaints(): Promise<{ items: ComplaintRecord[] }> {
    return request('/api/records/complaints');
  },

  workflowTurn(params: {
    text: string;
    sessionId: string;
    location?: { latitude?: number; longitude?: number; address?: string } | null;
  }): Promise<{
    session_id: string;
    workflow_type: string | null;
    stage: string;
    asking_field?: string | null;
    collected_details: Record<string, unknown>;
    selected_option?: Record<string, unknown> | null;
    cart_items?: { id?: string; name: string; brand?: string; merchant?: string; quantity: number; price?: number | null; variant?: string | null }[];
    search_results?: Record<string, unknown>[];
    quote?: {
      status: string;
      subtotal: number | null;
      delivery_fee: number | null;
      taxes: number | null;
      total_amount: number | null;
      currency: string;
      message: string;
    } | null;
    integration_status: string;
    execution_status?: string;
    auto_open?: boolean;
    handoff_links?: { platform: string; url: string; note: string }[];
    assistant_message: string;
    execution_result: Record<string, unknown> | null;
  }> {
    return request('/api/workflow/turn', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        text: params.text,
        session_id: params.sessionId,
        location: params.location ?? undefined,
      }),
    });
  },

  workflowCart(params: {
    sessionId: string;
    action: 'add' | 'update_qty' | 'remove' | 'clear';
    item?: Record<string, unknown>;
    itemIndex?: number;
    quantity?: number;
  }): Promise<{
    session_id: string;
    workflow_type?: string;
    cart_items: { id?: string; name: string; brand?: string; merchant?: string; quantity: number; price?: number | null; variant?: string | null }[];
  }> {
    return request('/api/workflow/cart', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        session_id: params.sessionId,
        action: params.action,
        item: params.item,
        item_index: params.itemIndex,
        quantity: params.quantity,
      }),
    });
  },

  getIntegrationsStatus(): Promise<{
    integrations: {
      service_key: string;
      display_name: string;
      provider_name: string;
      status: 'CONNECTED' | 'NOT_CONNECTED' | 'ERROR';
      configured_env_vars: string[];
      missing_env_vars: string[];
      detail: string;
    }[];
    note: string;
  }> {
    return request('/api/integrations/status');
  },

  loadSttModel(): Promise<{ provider: string; model_name: string; available: boolean; detail: string }> {
    return request('/api/stt/load', { method: 'POST' });
  },

  getReminders(): Promise<{ items: { id: string; title: string; remind_date: string | null; remind_time: string | null; status: string; created_at: string }[] }> {
    return request('/api/utilities/reminders');
  },

  deleteReminder(id: string): Promise<{ deleted: boolean }> {
    return request(`/api/utilities/reminders/${encodeURIComponent(id)}`, { method: 'DELETE' });
  },

  getNotes(): Promise<{ items: { id: string; title: string; content: string; created_at: string }[] }> {
    return request('/api/utilities/notes');
  },

  deleteNote(id: string): Promise<{ deleted: boolean }> {
    return request(`/api/utilities/notes/${encodeURIComponent(id)}`, { method: 'DELETE' });
  },

  clearContext(sessionId: string): Promise<{ session_id: string; cleared: boolean }> {
    return request(`/api/context/${encodeURIComponent(sessionId)}`, {
      method: 'DELETE',
    });
  },
};
