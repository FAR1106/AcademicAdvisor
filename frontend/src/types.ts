export type Role = "super_admin" | "college_admin" | "student";
/** Sign-in form a user chose. Only checked against the account's real role by the backend; it never grants one. */
export type Portal = Role;
export type ArchitectureKey = "prompt_only" | "rag" | "lora" | "hybrid";

export interface User {
  id: number;
  email: string;
  full_name: string;
  role: Role;
  is_demo: boolean;
  email_verified: boolean;
  student_number?: string | null;
  designation?: string | null;
  institution: { id: number; name: string; slug: string; status: string; is_demo: boolean } | null;
  created_at: string;
}

export interface Architecture {
  key: ArchitectureKey;
  label: string;
  description: string;
  available: boolean;
  unavailable_reason: string | null;
  model: string | null;
  base_model: string;
  uses_retrieval: boolean;
  uses_adapter: boolean;
  retrieval_top_k: number | null;
  dataset_version_number: number | null;
  adapter_version_number: number | null;
  adapter_freshness: "current" | "outdated" | "unknown" | "not_ready" | null;
  adapter_trained_dataset_version_number: number | null;
}

export interface AdapterView {
  id: number;
  version_number: number;
  status: string;
  is_active: boolean;
  base_model: string;
  hf_base_model: string;
  ollama_model_name: string | null;
  trained_dataset_version_number: number | null;
  freshness: "current" | "outdated" | "unknown" | "not_ready";
  config: Record<string, unknown>;
  metrics: Record<string, unknown>;
  error: string | null;
  created_at: string;
  completed_at: string | null;
}

export interface ModelStatus {
  architectures: Architecture[];
  default_architecture: ArchitectureKey;
  configuration: {
    base_model: string;
    embedding_model: string;
    temperature: number;
    max_generation_tokens: number;
    context_length: number;
    retrieval_top_k: number;
    default_architecture: ArchitectureKey;
    hf_base_model: string;
  };
  ollama: { reachable: boolean; version?: string; models: string[]; loaded: LoadedModel[]; error?: string };
  dataset: { published_version_id: number | null; published_version_number: number | null; course_count: number; published_at: string | null };
  index: { status: string; vectors: number; expected: number; embedding_model?: string; error?: string };
  active_adapter: AdapterView | null;
}

export interface LoadedModel {
  name: string;
  size_bytes: number;
  gpu_fraction: number | null;
  context_length: number | null;
}

export interface Source {
  course_code: string;
  title: string | null;
  match: "exact" | "semantic";
  similarity: number | null;
  source_record: string | null;
}

export interface Timings {
  total_ms?: number | null;
  ttft_ms?: number | null;
  first_activity_ms?: number | null;
  thinking_ms?: number | null;
  generation_ms?: number | null;
  embedding_ms?: number | null;
  retrieval_ms?: number | null;
  database_ms?: number | null;
  prompt_ms?: number | null;
  preprocessing_ms?: number | null;
  model_load_ms?: number | null;
  prompt_eval_ms?: number | null;
  queue_ms?: number | null;
  prompt_tokens?: number | null;
  output_tokens?: number | null;
  tokens_per_second?: number | null;
  embedding_cached?: boolean;
}

export interface ChatMessage {
  id: number | string;
  role: "user" | "assistant";
  content: string;
  architecture?: ArchitectureKey | null;
  model_name?: string | null;
  sources?: Source[];
  timings?: Timings | null;
  validation?: { warnings?: string[]; ungrounded_codes?: string[]; not_in_catalog?: string[] } | null;
  error?: string | null;
  created_at?: string;
  streaming?: boolean;
  phase?: "queued" | "retrieving" | "thinking" | "answering";
}

export interface ChatSessionSummary {
  id: number;
  title: string;
  architecture: ArchitectureKey;
  created_at: string;
  updated_at: string;
}

export interface ColumnSuggestion {
  column: string;
  target: string;
  confidence: number;
  reason: string;
  sample_values: string[];
  filled_ratio: number;
  needs_review: boolean;
}

export interface Inspection {
  file_format: string;
  row_count: number;
  columns: string[];
  suggestions: ColumnSuggestion[];
  preview: Record<string, string | null>[];
  notes: string[];
  needs_review: boolean;
  missing_required: string[];
  unmapped_fields: string[];
}

export interface ValidationReport {
  status: "valid" | "valid_with_warnings" | "invalid";
  total_rows: number;
  valid_records: number;
  rejected_rows: number;
  duplicate_rows: number;
  conflicting_duplicates: number;
  errors: { row: number; issue: string; value: string | null }[];
  warnings: { type: string; count: number; message: string }[];
  duplicates: { row: number; course_code: string; first_seen: string; kind: string; resolution: string }[];
  field_coverage: Record<string, number>;
  fields_not_provided: string[];
  requisite_summary: Record<string, number>;
  truncated: boolean;
}

export interface Upload {
  id: number;
  filename: string;
  file_format: string;
  file_size: number;
  status: string;
  row_count: number;
  inspection: Inspection;
  confirmed_mapping: Record<string, string> | null;
  validation_report: ValidationReport | null;
  created_at: string;
}

export interface NormalisedPreview {
  course_code: string;
  course_title: string | null;
  credits: string | null;
  department: string | null;
  academic_period: string | null;
  description: string | null;
  prerequisites: string[];
  corequisites: string[];
  document: string;
}

export interface DatasetVersion {
  id: number;
  version_number: number;
  source_filename: string;
  upload_timestamp: string;
  validation_status: string;
  publication_status: "draft" | "indexing" | "indexed" | "published" | "archived" | "failed";
  course_count: number;
  embedding_model: string | null;
  index_status: { stage?: string; total?: number; embedded?: number; to_embed?: number; reused?: number; seconds?: number; error?: string | null };
  published_at: string | null;
  is_published: boolean;
}

export interface MappingTarget {
  value: string;
  label: string;
  single: boolean;
}

export interface AuditEntry {
  id: number;
  action: string;
  entity_type: string | null;
  entity_id: number | null;
  details: Record<string, unknown> | null;
  user?: string | null;
  institution_id?: number | null;
  created_at: string;
}

export interface ArchSummary {
  status: "COMPLETED" | "PENDING" | "FAILED";
  reason?: string;
  questions?: number;
  answered?: number;
  errors?: number;
  automated?: {
    correctness: number | null;
    hallucination_rate: number | null;
    abstention_rate: number | null;
    relevance: number | null;
    semantic_similarity: number | null;
    context_faithfulness: number | null;
    retrieval_precision: number | null;
    retrieval_recall: number | null;
    correctness_by_category: Record<string, number | null>;
  };
  human?: { reviewed: number; correctness: number | null; hallucination_rate: number | null };
  latency?: Record<string, number | null>;
  cost?: Record<string, number | null>;
}

export interface EvalRun {
  id: number;
  status: "pending" | "running" | "completed" | "failed" | "cancelled";
  architectures: ArchitectureKey[];
  question_count: number;
  completed_items: number;
  total_items: number;
  dataset_version_number: number | null;
  adapter_version_number: number | null;
  per_category: number | null;
  results_file: string | null;
  error: string | null;
  created_at: string;
  completed_at: string | null;
  summary: Record<string, ArchSummary> | null;
}

export interface EvalResult {
  id: number;
  question_id: string;
  category: string;
  architecture: ArchitectureKey;
  model_name: string | null;
  question: string;
  reference_answer: string;
  generated_answer: string | null;
  metrics: Record<string, unknown> & { correctness?: number; hallucination?: boolean };
  timings: Timings;
  retrieved: Source[];
  resources: Record<string, number | boolean | null>;
  error: string | null;
  human_correctness: number | null;
  human_hallucination: boolean | null;
  human_notes: string | null;
  reviewed_at: string | null;
}

export interface EvalRunDetail extends EvalRun {
  summary: Record<string, ArchSummary>;
  results: EvalResult[];
}

export interface TrainingRecord {
  adapter_id: number;
  version_number: number;
  status: string;
  is_active: boolean;
  trained_dataset_version_number: number | null;
  history: { step: number; epoch: number; train_loss?: number; validation_loss?: number }[];
  initial_validation_loss: number | null;
  final_validation_loss: number | null;
  final_train_loss: number | null;
  training_seconds: number | null;
  trainable_parameters: number | null;
  train_examples: number | null;
  validation_examples: number | null;
  training_courses: number | null;
  device: string | null;
  dtype: string | null;
}
