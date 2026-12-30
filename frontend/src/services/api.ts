import axios, { AxiosError } from 'axios';
import type {
  DocumentParseResult,
  Finding,
  HealthResponse,
  HumanDecisionPayload,
  Playbook,
  PlaybookValidationResponse,
  ReviewAcceptedResponse,
  ReviewPreviewResponse,
  ReviewRequest,
  ReviewResult,
  ReviewSummary,
  SampleContractResponse,
  SimulationChange,
  SimulationResponse,
  ExecutionEvent,
} from '@/types/api';

const baseURL = import.meta.env.VITE_API_BASE_URL || '/api';

export const apiClient = axios.create({
  baseURL,
  timeout: 30000,
  headers: {
    'Content-Type': 'application/json',
  },
});

export interface ApiErrorInfo {
  status?: number;
  code?: string;
  message: string;
  details?: Record<string, unknown>;
}

export function extractApiErrorInfo(error: unknown): ApiErrorInfo {
  if (axios.isCancel(error)) {
    return { code: 'CANCELLED', message: 'Request cancelled.' };
  }
  if (axios.isAxiosError(error)) {
    const axiosError = error as AxiosError<{ detail?: unknown }>;
    if (axiosError.code === 'ECONNABORTED' || /timeout/i.test(axiosError.message || '')) {
      return {
        code: 'TIMEOUT',
        message: 'The server is taking longer than expected.',
      };
    }
    const status = axiosError.response?.status;
    if (!axiosError.response) {
      return {
        code: 'NETWORK_ERROR',
        message: 'Unable to connect to the review server.',
      };
    }
    const detail = axiosError.response?.data?.detail;
    if (detail && typeof detail === 'object') {
      const obj = detail as { code?: string; message?: string; details?: Record<string, unknown> };
      return {
        status,
        code: obj.code,
        message: obj.message || axiosError.message || 'Request failed.',
        details: obj.details,
      };
    }
    if (typeof detail === 'string') {
      return { status, message: detail };
    }
    if (status === 429) {
      return { status, code: 'RATE_LIMIT', message: 'API rate limit reached. Please retry shortly.' };
    }
    if (status === 502 || status === 503 || status === 504) {
      return { status, code: 'SERVICE_UNAVAILABLE', message: 'Unable to connect to the review server.' };
    }
    return { status, message: axiosError.message || 'Request failed.' };
  }
  if (error instanceof Error) {
    return { message: error.message };
  }
  return { message: 'An unexpected error occurred.' };
}

export function extractApiError(error: unknown): string {
  return extractApiErrorInfo(error).message;
}

export async function fetchHealth(): Promise<HealthResponse> {
  const { data } = await apiClient.get<HealthResponse>('/health');
  return data;
}

export async function fetchDefaultPlaybook(): Promise<Playbook> {
  const { data } = await apiClient.get<Playbook>('/playbook/default');
  return data;
}

export async function validatePlaybook(
  playbook: Playbook,
): Promise<PlaybookValidationResponse> {
  const { data } = await apiClient.post<PlaybookValidationResponse>(
    '/playbook/validate',
    playbook,
  );
  return data;
}

export async function fetchSampleContract(): Promise<SampleContractResponse> {
  const { data } = await apiClient.get<SampleContractResponse>('/samples/contract');
  return data;
}

export async function uploadDocumentFile(file: File): Promise<DocumentParseResult> {
  const formData = new FormData();
  formData.append('file', file);
  const { data } = await apiClient.post<DocumentParseResult>('/documents/upload', formData, {
    headers: { 'Content-Type': 'multipart/form-data' },
    timeout: 60000,
  });
  return data;
}

export async function parseContractText(
  contractText: string,
  title?: string,
): Promise<DocumentParseResult> {
  const { data } = await apiClient.post<DocumentParseResult>('/documents/parse', {
    contract_text: contractText,
    title,
  });
  return data;
}

export async function createReview(payload: ReviewRequest): Promise<ReviewAcceptedResponse> {
  const { data } = await apiClient.post<ReviewAcceptedResponse>('/reviews', payload);
  return data;
}

export async function fetchReview(reviewId: string, signal?: AbortSignal): Promise<ReviewResult> {
  const { data } = await apiClient.get<ReviewResult>(`/reviews/${reviewId}`, {
    signal,
    timeout: 45000,
  });
  return data;
}

export async function fetchReviewTrace(reviewId: string, signal?: AbortSignal): Promise<ExecutionEvent[]> {
  const { data } = await apiClient.get<ExecutionEvent[]>(`/reviews/${reviewId}/trace`, {
    signal,
    timeout: 30000,
  });
  return data;
}

export async function fetchReviewSummary(reviewId: string): Promise<ReviewSummary> {
  const { data } = await apiClient.get<ReviewSummary>(`/reviews/${reviewId}/summary`);
  return data;
}

export async function fetchReviewPreview(reviewId: string, signal?: AbortSignal): Promise<ReviewPreviewResponse> {
  const { data } = await apiClient.get<ReviewPreviewResponse>(`/reviews/${reviewId}/preview`, {
    signal,
    timeout: 30000,
  });
  return data;
}

export async function submitFindingDecision(
  reviewId: string,
  findingId: string,
  payload: HumanDecisionPayload,
): Promise<Finding> {
  const { data } = await apiClient.patch<Finding>(
    `/reviews/${reviewId}/findings/${findingId}`,
    payload,
  );
  return data;
}

export async function simulatePolicy(
  reviewId: string,
  changes: SimulationChange[],
): Promise<SimulationResponse> {
  const { data } = await apiClient.post<SimulationResponse>(
    `/reviews/${reviewId}/simulate`,
    { changes },
  );
  return data;
}

export async function downloadReviewExport(
  reviewId: string,
  format: 'docx' | 'json' | 'markdown',
  options?: { includeTrace?: boolean; includeAcceptedOnly?: boolean },
): Promise<string> {
  const response = await apiClient.post(
    `/reviews/${reviewId}/export`,
    {
      format,
      include_trace: options?.includeTrace ?? true,
      include_accepted_only: options?.includeAcceptedOnly ?? false,
    },
    { responseType: 'blob', timeout: 60000 },
  );

  const disposition = String(response.headers['content-disposition'] || '');
  const match = disposition.match(/filename="?([^"]+)"?/i);
  const ext = format === 'markdown' ? 'md' : format;
  const filename = match?.[1] || `clauselens_${reviewId}.${ext}`;

  const blob = response.data as Blob;
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement('a');
  anchor.href = url;
  anchor.download = filename;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  return filename;
}

export type GroundingStatus = 'GROUNDED' | 'PARTIALLY_GROUNDED' | 'INSUFFICIENT_EVIDENCE';

export interface ChatMessagePayload {
  role: 'user' | 'assistant';
  content: string;
}

export interface ChatCitation {
  clause_id?: string | null;
  section_number?: string | null;
  quote?: string | null;
  finding_id?: string | null;
  label?: string | null;
}

export interface ContractChatResponse {
  answer: string;
  citations: ChatCitation[];
  grounding_status: GroundingStatus;
  suggested_questions: string[];
  context_truncated: boolean;
  incomplete_analysis: boolean;
}

export async function askContractQuestion(
  reviewId: string,
  question: string,
  history: ChatMessagePayload[],
): Promise<ContractChatResponse> {
  const { data } = await apiClient.post<ContractChatResponse>(
    `/reviews/${reviewId}/chat`,
    { question, history: history.slice(-6) },
    { timeout: 45000 },
  );
  return data;
}
