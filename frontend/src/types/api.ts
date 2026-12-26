export type IntentType =
  | 'BOOK_APPOINTMENT'
  | 'CHECK_ORDER_STATUS'
  | 'REGISTER_COMPLAINT'
  | 'UNKNOWN';

export type RequestStatus =
  | 'PROCESSING'
  | 'NEEDS_CLARIFICATION'
  | 'AWAITING_CONFIRMATION'
  | 'CONFIRMED'
  | 'EXECUTED'
  | 'FAILED'
  | 'CANCELLED'
  | 'UNKNOWN';

export type InputType = 'text' | 'audio';

export interface ConfidenceBreakdown {
  final_score: number;
  intent_score: number;
  entity_completeness: number;
  stt_score: number | null;
  method: string;
  is_calibrated: boolean;
  disclaimer: string;
  factors: string[];
}

export interface AudioQualityReport {
  is_acceptable: boolean;
  filename: string | null;
  content_type: string | null;
  file_size_bytes: number;
  original_format: string | null;
  sample_rate_hz: number | null;
  channels: number | null;
  duration_seconds: number;
  rms_energy: number;
  peak_amplitude: number;
  estimated_snr_db: number | null;
  silence_ratio: number;
  clipping_ratio: number;
  denoise_applied: boolean;
  gain_applied_db?: number;
  trimmed_seconds?: number;
  is_low_volume?: boolean;
  is_likely_noise_only?: boolean;
  issues: string[];
  recommendations: string[];
}

export interface STTMetadata {
  provider: string;
  model_name: string;
  language_detected: string | null;
  language_probability: number | null;
  avg_logprob: number | null;
  no_speech_prob: number | null;
  compression_ratio: number | null;
  duration_seconds: number | null;
  segments_count: number;
  warnings: string[];
}

export interface ExtractedEntityRecord {
  entity_type: string;
  entity_value: string;
  normalized_value: string | null;
  source: string;
  is_valid: boolean;
  validation_note: string | null;
}

export interface StructuredActionResponse {
  request_id: string;
  session_id: string;
  group_id: string | null;
  segment_index: number;
  input_type: InputType;
  original_input: string;
  recognized_transcription: string | null;
  normalized_text: string | null;
  intent: IntentType;
  entities: Record<string, string | number | null>;
  entity_details: ExtractedEntityRecord[];
  missing_entities: string[];
  confidence: number;
  confidence_breakdown: ConfidenceBreakdown | null;
  status: RequestStatus;
  requires_clarification: boolean;
  requires_confirmation: boolean;
  clarification_prompt: string | null;
  confirmation_prompt?: string | null;
  assistant_message?: string | null;
  audio_quality: AudioQualityReport | null;
  stt_metadata: STTMetadata | null;
  execution_result: Record<string, unknown> | null;
  error_message: string | null;
  processing_time_ms: number | null;
  context_applied: boolean;
  context_note: string | null;
  created_at: string;
  updated_at: string;
  executed_at: string | null;
}

export interface ProcessPipelineResponse {
  group_id: string | null;
  session_id: string;
  input_type: InputType;
  original_input: string;
  recognized_transcription: string | null;
  audio_quality: AudioQualityReport | null;
  stt_metadata: STTMetadata | null;
  is_multi_intent: boolean;
  multi_intent_note: string | null;
  context_note: string | null;
  assistant_message?: string | null;
  conversation_action?: string | null;
  requests: StructuredActionResponse[];
}

export interface TranscribeOnlyResponse {
  transcription: string;
  audio_quality: AudioQualityReport;
  stt_metadata: STTMetadata;
}

export interface RequestListResponse {
  total: number;
  limit: number;
  offset: number;
  items: StructuredActionResponse[];
}

export interface DashboardStatsResponse {
  total_requests: number;
  executed_requests: number;
  needs_clarification: number;
  awaiting_confirmation: number;
  failed_requests: number;
  unknown_requests: number;
  cancelled_requests: number;
  intent_distribution: Record<string, number>;
  status_distribution: Record<string, number>;
  recent_activity: StructuredActionResponse[];
}

export interface AnalyticsResponse {
  total_requests: number;
  by_intent: Record<string, number>;
  by_status: Record<string, number>;
  by_input_type: Record<string, number>;
  action_outcomes: Record<string, number>;
  clarification_count: number;
  clarification_rate: number | null;
  avg_processing_time_ms: number | null;
  min_processing_time_ms: number | null;
  max_processing_time_ms: number | null;
  avg_confidence_by_intent: Record<string, number>;
  confidence_disclaimer: string;
  appointments_count: number;
  complaints_count: number;
  demo_orders_count: number;
  evaluation_status: string;
}

export interface HealthResponse {
  status: string;
  app_name: string;
  version: string;
  database_connected: boolean;
  supported_language_pair: string;
  supported_intents: string[];
  intent_classifier_type: string;
  stt_provider: string;
  stt_model_name: string;
  stt_available: boolean;
  stt_status_detail: string;
  ffmpeg_available: boolean;
  soundfile_available: boolean;
  thresholds: Record<string, number>;
  audio_limits: Record<string, number>;
  privacy_note: string;
}

export interface DemoOrderRecord {
  order_id: string;
  customer_label: string;
  item_name: string;
  status: string;
  estimated_delivery: string | null;
  last_update: string;
  location: string | null;
  is_demo_data: boolean;
  updated_at: string;
}

export interface AppointmentRecord {
  id: string;
  request_id: string;
  appointment_date: string;
  appointment_time: string;
  service_or_person: string | null;
  notes: string | null;
  status: string;
  created_at: string;
}

export interface ComplaintRecord {
  id: string;
  request_id: string;
  ticket_number: string;
  complaint_description: string;
  order_id: string | null;
  category: string;
  status: string;
  created_at: string;
}
