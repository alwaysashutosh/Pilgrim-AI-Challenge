export interface User {
  id: string;
  name: string;
  role: string;
}

export interface Product {
  product_code: string;
  product_name: string;
  variant: string;
  net_quantity: string;
  mrp_inr: number;
  ingredients_in_order: string[];
  approved_claims: string[];
}

export interface CheckFinding {
  id: number;
  artwork: string;
  error_type: string;
  rule_id: string;
  detail: string;
  panel: "FRONT" | "BACK" | "SINGLE" | null;
  bbox: [number, number, number, number] | null;
  severity: "ERROR" | "WARNING" | "INFO";
  source: "RULE" | "GEOMETRY" | "AI";
}

export interface ApprovalStep {
  step_order: number;
  step_role: string;
  step_label: string;
  status: "PENDING" | "WAITING" | "APPROVED" | "REJECTED" | "SKIPPED";
  started_at: string | null;
  acted_at: string | null;
  duration_seconds: number | null;
  actor_id: string | null;
  actor_name: string | null;
  comment: string | null;
}

export interface ArtworkVersion {
  id: string;
  family_id: string;
  version_number: number;
  artwork_label: string;
  image_filename: string;
  image_url: string;
  image_sha256: string;
  matched_product_code: string | null;
  matched_product_name: string | null;
  uploaded_by: string;
  uploaded_by_name: string;
  uploaded_at: string;
  status: "IN_REVIEW" | "CHANGES_REQUESTED" | "READY_TO_PRINT" | "SUPERSEDED";
  is_final: boolean;
  current_step: string | null;
  current_step_label: string | null;
  waiting_on: string | null;
  waiting_seconds: number | null;
  total_cycle_seconds: number;
  step_started_at: string | null;
  completed_at: string | null;
  auto_check_clean: boolean;
  engine_notes: string[];
  findings: CheckFinding[];
  approval_steps: ApprovalStep[];
}

export interface ArtworkFamilySummary {
  id: string;
  title: string;
  product_code: string | null;
  latest_version_number: number;
  final_version_id: string | null;
  final_version_number: number | null;
  latest_status: ArtworkVersion["status"] | null;
  waiting_on: string | null;
  waiting_seconds: number | null;
  created_at: string;
  updated_at: string;
  version_count: number;
}

export interface AuditEvent {
  id: number;
  seq_no: number;
  family_id: string;
  version_id: string;
  event_type: string;
  actor_id: string;
  actor_name: string;
  actor_role: string;
  step_name: string | null;
  comment: string | null;
  step_duration_sec: number | null;
  metadata_json: string;
  created_at: string;
  prev_hash: string;
  entry_hash: string;
}

export interface AuditIntegrity {
  valid: boolean;
  total_events: number;
  broken_seq_no: number | null;
  head_hash?: string;
  reason: string;
}

export interface FamilyHistory {
  family: {
    id: string;
    title: string;
    product_code: string | null;
    latest_version_number: number;
    final_version_id: string | null;
    final_version_number: number | null;
    created_at: string;
    updated_at: string;
  };
  versions: ArtworkVersion[];
  audit_events: AuditEvent[];
  audit_integrity: AuditIntegrity;
}
