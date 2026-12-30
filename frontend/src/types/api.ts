export type SourceType = 'text' | 'sample' | 'pdf' | 'docx';

export type ConstraintOperator = 'gte' | 'lte' | 'eq' | 'required' | 'semantic';

export type EvaluationType = 'deterministic' | 'semantic' | 'hybrid';

export type FindingStatus =
  | 'COMPLIANT'
  | 'DEVIATION'
  | 'HUMAN_REVIEW'
  | 'MISSING_CLAUSE'
  | 'OUTSIDE_PLAYBOOK'
  | 'INCOMPLETE';

export type Severity =
  | 'CRITICAL'
  | 'HIGH'
  | 'MEDIUM'
  | 'LOW'
  | 'INFORMATIONAL';

export type ConfidenceLevel = 'HIGH' | 'MEDIUM' | 'LOW' | 'UNDETERMINED';

export type HumanDecision =
  | 'PENDING'
  | 'ACCEPTED'
  | 'REJECTED'
  | 'EDITED'
  | 'ESCALATED';

export type DecisionAction = 'ACCEPT' | 'REJECT' | 'EDIT' | 'ESCALATE' | 'RESET';

export type DecisionCategory =
  | 'AUTO_SUGGEST'
  | 'HUMAN_REVIEW'
  | 'MANDATORY_ESCALATION'
  | 'REQUEST_CLARIFICATION'
  | 'COMPLIANT';

export type RecommendedAction =
  | 'NO_ACTION'
  | 'SUGGEST_EDIT'
  | 'ESCALATE'
  | 'REQUEST_CLARIFICATION'
  | 'REVIEW_ADVISORY'
  | 'RETRY_ANALYSIS';

export type ReplacementValidationStatus =
  | 'VERIFIED'
  | 'REQUIRES_REVIEW'
  | 'INVALID'
  | 'NOT_AVAILABLE';

export type ReviewStatus =
  | 'CREATED'
  | 'PROCESSING'
  | 'COMPLETED'
  | 'PARTIAL'
  | 'FAILED';

export type ExecutionStatus =
  | 'PENDING'
  | 'RUNNING'
  | 'SUCCESS'
  | 'FAILED'
  | 'SKIPPED';

export type ExecutionSource =
  | 'GEMINI_REQUESTED'
  | 'ORCHESTRATOR'
  | 'DETERMINISTIC_VALIDATOR'
  | 'FALLBACK';

export interface HealthResponse {
  service: string;
  version: string;
  status: string;
  environment: string;
  llm_provider?: string | null;
  llm_model?: string | null;
  ai_provider_configured: boolean;
  ai_provider_verified?: boolean;
  semantic_fallback_enabled?: boolean;
  semantic_fallback_configured?: boolean;
  secondary_provider?: string | null;
  secondary_model?: string | null;
}

export interface ParsedSection {
  clause_id: string;
  section_number?: string | null;
  heading: string;
  original_text: string;
  start_offset: number;
  end_offset: number;
  segmentation_method: string;
}

export interface DocumentParseResult {
  document_id: string;
  title: string;
  filename?: string | null;
  extracted_text: string;
  source_type: SourceType;
  character_count: number;
  content_hash: string;
  parsed_sections: ParsedSection[];
  extraction_warnings: string[];
}

export interface ContractClause {
  id: string;
  section_number?: string | null;
  title: string;
  original_text: string;
  start_offset: number;
  end_offset: number;
  document_id: string;
}

export interface SampleContractMetadata {
  id: string;
  source_type: SourceType;
  filename: string;
  content_hash: string;
  char_count: number;
  line_count: number;
  section_count: number;
  updated_at: string;
}

export interface SampleContractResponse {
  title: string;
  contract_text: string;
  metadata: SampleContractMetadata;
}

export interface RuleConstraint {
  metric?: string | null;
  operator: ConstraintOperator;
  value?: number | boolean | string | null;
  unit?: string | null;
  description?: string | null;
}

export interface EscalationPolicy {
  escalate_on_deviation: boolean;
  escalate_on_uncertainty: boolean;
  reason?: string | null;
}

export interface PlaybookRule {
  id: string;
  category: string;
  original_rule_text: string;
  rationale: string;
  evaluation_type: EvaluationType;
  constraints: RuleConstraint[];
  escalation_policy: EscalationPolicy;
  enabled: boolean;
  version: string;
}

export interface Playbook {
  name: string;
  version: string;
  description?: string | null;
  rules: PlaybookRule[];
}

export interface PlaybookValidationError {
  rule_id?: string | null;
  field: string;
  code: string;
  message: string;
  details?: Record<string, unknown> | null;
}

export interface PlaybookValidationResponse {
  valid: boolean;
  playbook_version?: string | null;
  rule_count: number;
  errors: PlaybookValidationError[];
  warnings: string[];
}

export interface ValidationCheckResult {
  check_name: string;
  passed: boolean;
  message?: string | null;
  details?: Record<string, unknown> | null;
}

export interface RedlineValidationReport {
  status: ReplacementValidationStatus;
  validation_checks: ValidationCheckResult[];
  corrected_constraints: string[];
  remaining_issues: string[];
  newly_introduced_terms: string[];
  validation_explanation: string;
  target_start?: number | null;
  target_end?: number | null;
  ambiguous_target: boolean;
  revised_numeric_values: Array<Record<string, unknown>>;
  post_edit_numeric_result?: string | null;
}

export interface NumericEvaluation {
  rule_id?: string | null;
  constraint_id?: string | null;
  category?: string;
  obligation_id?: string | null;
  metric?: string | null;
  operator?: string | null;
  required_value?: number | boolean | string | null;
  required_unit?: string | null;
  actual_value?: number | boolean | string | null;
  actual_unit?: string | null;
  comparison_result: string;
  explanation?: string;
  policy_reference?: string;
  requires_review?: boolean;
}

export interface Finding {
  id: string;
  clause_id?: string | null;
  section_number?: string | null;
  rule_id?: string | null;
  constraint_id?: string | null;
  obligation_id?: string | null;
  category: string;
  title: string;
  original_text?: string | null;
  source_quote?: string | null;
  evidence_start?: number | null;
  evidence_end?: number | null;
  evidence_verified?: boolean | null;
  extracted_values: Record<string, unknown>;
  expected_values: Record<string, unknown>;
  numeric_evaluation?: NumericEvaluation | null;
  numeric_outcome?: string | null;
  semantic_outcome?: string | null;
  affected_party?: string | null;
  conclusion_source: string;
  explanation: string;

  replacement_target?: string | null;
  target_start?: number | null;
  target_end?: number | null;
  suggested_replacement?: string | null;
  original_ai_replacement?: string | null;
  reviewer_edited_replacement?: string | null;
  replacement_rationale?: string | null;
  suggested_action?: string | null;
  replacement_verified: boolean;
  replacement_validation_status: ReplacementValidationStatus;
  redline_validation?: RedlineValidationReport | null;

  severity: Severity;
  finding_status: FindingStatus;
  confidence_level: ConfidenceLevel;
  confidence_reasons: string[];
  decision_category?: DecisionCategory;
  escalation_source?: string | null;
  recommended_action: RecommendedAction;
  mandatory_escalation: boolean;
  auto_suggestion_allowed: boolean;
  requires_human_review: boolean;
  human_review_reasons: string[];
  unresolved_questions: string[];
  verification_checks: Record<string, boolean>;
  finding_reliable?: boolean | null;
  suggested_action_permitted?: boolean | null;
  human_approval_mandatory?: boolean | null;
  is_advisory: boolean;
  post_edit_resolved: boolean;
  edit_id?: string | null;

  validation_results: ValidationCheckResult[];
  human_decision: HumanDecision;
  reviewer_notes?: string | null;
}

export interface UsageMetadata {
  model_name?: string | null;
  input_tokens?: number | null;
  output_tokens?: number | null;
  total_tokens?: number | null;
  api_request_count: number;
  tool_execution_count: number;
}

export interface ExecutionEvent {
  id: string;
  review_id: string;
  sequence_number: number;
  step_name: string;
  tool_name?: string | null;
  execution_source: ExecutionSource;
  status: ExecutionStatus;
  started_at: string;
  completed_at?: string | null;
  duration_ms?: number | null;
  safe_input_summary: Record<string, unknown>;
  safe_output_summary: Record<string, unknown>;
  error_message?: string | null;
  retry_count: number;
}

export interface ProposedEdit {
  edit_id: string;
  finding_id: string;
  clause_id?: string | null;
  original_start: number;
  original_end: number;
  original_text: string;
  replacement_text: string;
  document_hash: string;
  verification_status: ReplacementValidationStatus;
  conflict_ids: string[];
  decision_status: HumanDecision;
  is_insertion: boolean;
}

export interface EditConflict {
  conflict_id: string;
  edit_ids: string[];
  finding_ids: string[];
  clause_id?: string | null;
  overlap_start: number;
  overlap_end: number;
  reason: string;
}

export interface DecisionAuditEvent {
  event_id: string;
  finding_id: string;
  previous_decision: HumanDecision;
  new_decision: HumanDecision;
  action: DecisionAction;
  timestamp: string;
  reviewer_notes?: string | null;
  edit_metadata: Record<string, unknown>;
  identity_note: string;
}

export interface RuleCoverageItem {
  rule_id: string;
  category: string;
  evaluated: boolean;
  coverage_state: string;
  business_resolution: string;
  finding_ids: string[];
  evaluated_constraints: string[];
  unresolved_constraints: string[];
  status?: FindingStatus | null;
  notes?: string | null;
}

export interface PolicyCoverageReport {
  total_active_rules: number;
  evaluated_rules: string[];
  partially_evaluated_rules: string[];
  unevaluated_rules: string[];
  potentially_missing_clauses: string[];
  not_applicable_rules: string[];
  unresolved_constraints: Array<Record<string, unknown>>;
  items: RuleCoverageItem[];
}

export interface ReviewSummary {
  total_clauses: number;
  total_active_rules: number;
  total_rules_checked: number;
  evaluated_rules: number;
  fully_evaluated_rules: number;
  partially_evaluated_rules: number;
  unresolved_rules: number;
  total_findings: number;
  compliant_findings: number;
  deviations: number;
  human_review_required: number;
  mandatory_escalations: number;
  auto_suggested_count?: number;
  needs_review_count?: number;
  clarification_needed_count?: number;
  missing_clauses: number;
  outside_playbook: number;
  advisory_observations: number;
  incomplete_checks: number;
  critical_findings: number;
  high_findings: number;
  medium_findings: number;
  low_findings: number;
  suggested_edits: number;
  accepted_suggestions: number;
  rejected_suggestions: number;
  edited_suggestions: number;
  pending_decisions: number;
  validated_resolutions: number;
  unresolved_deviations: number;
  conflicting_edits: number;
  total_duration_ms: number;
  counts_by_status: Record<string, number>;
  counts_by_severity: Record<string, number>;
  counts_by_confidence: Record<string, number>;
}

export interface ExtractedObligation {
  obligation_id: string;
  clause_id: string;
  category: string;
  obligation_type: string;
  raw_obligation_type?: string | null;
  subject_party?: string | null;
  beneficiary_party?: string | null;
  action: string;
  value?: number | boolean | string | null;
  unit?: string | null;
  comparison_context?: string | null;
  condition?: string | null;
  exceptions: string[];
  source_quote?: string | null;
  source_start?: number | null;
  source_end?: number | null;
  evidence_verified: boolean;
  ambiguity_notes: string[];
  numeric_conflict: boolean;
  numeric_conflict_detail?: string | null;
}

export interface ExtractedClause {
  clause_id: string;
  section_number?: string | null;
  heading: string;
  category: string;
  original_text: string;
  obligations: ExtractedObligation[];
}

export interface ContractExtraction {
  document_id: string;
  title: string;
  clauses: ExtractedClause[];
}

export interface ReviewResult {
  review_id: string;
  document_id: string;
  document_hash?: string | null;
  document_version: number;
  original_text?: string | null;
  revised_text?: string | null;
  playbook_version: string;
  status: ReviewStatus;
  current_stage?: string | null;
  failed_stage?: string | null;
  contract_metadata: Record<string, unknown>;
  playbook_snapshot?: Playbook | null;
  clauses: ContractClause[];
  extraction?: ContractExtraction | null;
  findings: Finding[];
  proposed_edits: ProposedEdit[];
  edit_conflicts: EditConflict[];
  decision_audit_log: DecisionAuditEvent[];
  constraint_reconciliation: Array<Record<string, unknown>>;
  execution_trace: ExecutionEvent[];
  rule_coverage: RuleCoverageItem[];
  policy_coverage?: PolicyCoverageReport | null;
  summary: ReviewSummary;
  usage_metadata?: UsageMetadata | null;
  processing_errors: string[];
  total_duration_ms?: number | null;
  created_at: string;
  completed_at?: string | null;
}

export interface ReviewAcceptedResponse {
  review_id: string;
  status: ReviewStatus;
}

export interface ReviewOptions {
  include_outside_playbook: boolean;
  generate_redlines: boolean;
  strict_evidence_validation: boolean;
}

export interface ReviewRequest {
  contract_text?: string;
  document_id?: string;
  playbook?: Playbook;
  review_options?: ReviewOptions;
}

export interface HumanDecisionPayload {
  action: DecisionAction;
  replacement_text?: string;
  reviewer_notes?: string;
  document_hash?: string;
  confirm_escalation_override?: boolean;
}

export interface ReviewPreviewResponse {
  review_id: string;
  document_id: string;
  document_hash?: string | null;
  document_version: number;
  is_draft: boolean;
  original_text: string;
  revised_text: string;
  accepted_edits: ProposedEdit[];
  pending_edits: ProposedEdit[];
  rejected_edits: ProposedEdit[];
  conflicts: EditConflict[];
  escalated_findings: string[];
  summary: ReviewSummary;
  generated_at: string;
}

export interface SimulationChange {
  rule_id: string;
  constraint_id: string;
  value: number | string | boolean;
  unit?: string | null;
}

export interface SimulationResultItem {
  rule_id: string;
  constraint_id: string;
  original_constraint: Record<string, unknown>;
  simulated_constraint: Record<string, unknown>;
  actual_contract_value: unknown;
  actual_contract_unit?: string | null;
  previous_numerical_result?: string | null;
  simulated_numerical_result: string;
  affected_findings: string[];
  explanation: string;
  requires_full_reanalysis: boolean;
}

export interface SimulationResponse {
  review_id: string;
  is_what_if_only: boolean;
  playbook_version: string;
  results: SimulationResultItem[];
  generated_at: string;
}
