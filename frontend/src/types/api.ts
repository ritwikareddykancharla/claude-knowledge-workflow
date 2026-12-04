export type ProviderName = 'anthropic' | 'bedrock' | 'local';
export type WorkflowStage = 'retrieval' | 'synthesis' | 'verification' | 'output';
export type SSEEventType =
  | 'stage_started'
  | 'stage_progress'
  | 'verification_result'
  | 'workflow_completed'
  | 'error';

export interface UserOut {
  id: string;
  email: string;
  full_name: string;
  role: string;
  created_at: string;
}

export interface TokenResponse {
  access_token: string;
  token_type: string;
  expires_in_seconds: number;
  user: UserOut;
}

export interface PacketSummary {
  id: string;
  title: string;
  domain: string;
  description: string;
  is_sample: boolean;
  document_count: number;
  total_chars: number;
  created_at: string;
}

export interface PacketDocument {
  id: string;
  doc_id: string;
  title: string;
  doc_type: string;
  version: string;
  content: string;
  char_count: number;
  sha256: string;
}

export interface PacketDetail {
  id: string;
  title: string;
  domain: string;
  description: string;
  is_sample: boolean;
  created_at: string;
  documents: PacketDocument[];
}

export interface DocumentUploadItem {
  doc_id: string;
  title: string;
  doc_type: 'sop' | 'msa' | 'runbook' | 'policy' | 'dpa' | 'sla';
  version: string;
  content: string;
}

export interface PacketCreatePayload {
  title: string;
  domain: string;
  description: string;
  documents: DocumentUploadItem[];
}

export interface CitationSpan {
  document_id: string;
  span_start: number;
  span_end: number;
  quote: string;
}

export interface ObligationItem {
  obligation_id: string;
  category: string;
  owner: string;
  requirement: string;
  metric_value: string | null;
  severity: 'critical' | 'high' | 'medium' | 'low';
  citation: CitationSpan;
  verified: boolean;
}

export interface ContradictionItem {
  contradiction_id: string;
  topic: string;
  severity: 'critical' | 'high' | 'medium' | 'low';
  description: string;
  value_a: string;
  value_b: string;
  citation_a: CitationSpan;
  citation_b: CitationSpan;
  recommended_resolution: string;
  verified: boolean;
}

export interface RejectedClaim {
  claim_type: 'obligation' | 'contradiction';
  claim_id: string;
  reason: string;
  document_id: string;
  span_start: number;
  span_end: number;
}

export interface VerificationReport {
  total_claims_checked: number;
  verified_claims: number;
  rejected_claims_count: number;
  citation_accuracy: number;
  all_citations_verified: boolean;
  rejected_claims: RejectedClaim[];
  verifier_notes: string;
}

export interface RemediationAction {
  action_id: string;
  priority: 'P0' | 'P1' | 'P2';
  owner: string;
  title: string;
  rationale: string;
  linked_contradiction_ids: string[];
}

export interface AuditDeliverable {
  executive_summary: string;
  overall_risk_level: 'critical' | 'high' | 'medium' | 'low';
  compliance_score: number;
  verified_citation_rate: number;
  obligations: ObligationItem[];
  contradictions: ContradictionItem[];
  verification_report: VerificationReport;
  remediation_actions: RemediationAction[];
}

export interface TokenUsageSummary {
  input_tokens: number;
  cache_write_tokens: number;
  cache_read_tokens: number;
  output_tokens: number;
  estimated_cost_usd: number;
  cache_hit_ratio: number;
}

export interface SSEEventPayload {
  event_type: SSEEventType;
  workflow_id: string;
  sequence_num: number;
  stage: WorkflowStage;
  timestamp: string;
  message: string;
  data: Record<string, unknown>;
}

export interface WorkflowEventRecord {
  sequence_num: number;
  event_type: SSEEventType;
  stage: WorkflowStage;
  payload: SSEEventPayload;
  created_at: string;
}

export interface WorkflowRun {
  id: string;
  packet_id: string;
  provider: ProviderName;
  model_id: string;
  execution_mode: string;
  prompt_caching_enabled: boolean;
  status: string;
  current_stage: WorkflowStage;
  cache_key: string | null;
  usage: TokenUsageSummary;
  latency_ms: number;
  stage_timings_ms: Record<string, number>;
  error_message: string | null;
  created_at: string;
  updated_at: string;
  completed_at: string | null;
  events: WorkflowEventRecord[];
  deliverable: AuditDeliverable | null;
}

export interface ProviderConfig {
  active_provider: ProviderName;
  available_providers: string[];
  anthropic_live_configured: boolean;
  bedrock_live_configured: boolean;
  anthropic_model: string;
  bedrock_model_id: string;
  prompt_caching_enabled: boolean;
  circuit_breaker_states: Record<
    string,
    {
      provider: string;
      state: string;
      consecutive_failures: number;
      failure_threshold: number;
      total_trips: number;
      retry_after_sec: number;
    }
  >;
}
