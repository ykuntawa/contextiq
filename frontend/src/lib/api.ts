const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

function getToken(): string | null {
  if (typeof window === "undefined") return null;
  return window.localStorage.getItem("contextiq_token");
}

export function setToken(token: string | null) {
  if (typeof window === "undefined") return;
  if (token) window.localStorage.setItem("contextiq_token", token);
  else window.localStorage.removeItem("contextiq_token");
}

async function request<T>(
  path: string,
  options: RequestInit = {}
): Promise<T> {
  const token = getToken();
  const headers = new Headers(options.headers);
  if (token) headers.set("Authorization", `Bearer ${token}`);
  if (options.body && !(options.body instanceof FormData)) {
    headers.set("Content-Type", "application/json");
  }

  const res = await fetch(`${API_URL}${path}`, { ...options, headers });

  if (!res.ok) {
    let detail = res.statusText;
    try {
      const body = await res.json();
      detail = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail);
    } catch {
      // ignore — use statusText
    }
    throw new ApiError(res.status, detail);
  }

  if (res.status === 204) return undefined as T;
  return res.json() as Promise<T>;
}

export const fetcher = <T>(path: string): Promise<T> => request<T>(path);

// A number picks an ApplicationInstance (instance_id); a string picks a
// connector's own natural record id (record_id, e.g. "INC0010142") — same
// distinction the backend's _get_source_record_for_context_object makes.
function sourceRecordParam(sourceRecordId: string | number): string {
  return typeof sourceRecordId === "number"
    ? `instance_id=${sourceRecordId}`
    : `record_id=${encodeURIComponent(sourceRecordId)}`;
}

// ---- Types (mirror app/api/*.py response models) ----

export interface LoginResponse {
  access_token: string;
  token_type: string;
  user_id: number;
  email: string;
  tenant_id: number;
}

export interface CurrentUser {
  user_id: number;
  email: string;
  tenant_id: number;
  role: string;
}

export interface Application {
  id: number;
  tenant_id: number;
  name: string;
  doc_type_name: string | null;
  description: string | null;
  status: string;
  extraction_prompt: string | null;
}

export interface ApplicationInstance {
  id: number;
  application_id: number;
  tenant_id: number;
  state: string;
  is_test: boolean;
  created_at: string;
  updated_at: string;
}

export interface InstanceWithApplication extends ApplicationInstance {
  application_name: string;
}

export interface PendingApproval {
  application_id: number;
  application_name: string;
  instance_id: number;
  state: string;
  to_state: string;
  approver_role: string;
  is_blocked: boolean;
  updated_at: string;
}

export interface ApplicationDocument {
  id: number;
  application_instance_id: number;
  tenant_id: number;
  filename: string;
  file_path: string;
  content_type: string | null;
  uploaded_at: string;
}

export interface ExtractedFieldRecord {
  id: number;
  application_instance_id: number;
  field_name: string;
  value: string;
  confidence: number;
  created_at: string;
}

export interface ExtractedFieldPreview {
  field_name: string;
  field_type: string;
  value: string;
  confidence: number;
}

export interface TestExtractionResult {
  fields: ExtractedFieldPreview[];
  input_tokens: number | null;
  output_tokens: number | null;
  cache_creation_input_tokens: number | null;
  cache_read_input_tokens: number | null;
  estimated_cost_usd: number | null;
}

export interface FieldDefinition {
  id: number;
  application_id: number;
  tenant_id: number;
  standard_field_id: number | null;
  field_name: string;
  field_type: string;
  is_required: boolean;
  is_duplicate_match_field: boolean;
  extraction_prompt: string | null;
}

export interface StandardField {
  id: number;
  tenant_id: number;
  name: string;
  field_type: string;
  description: string | null;
}

export interface StateDefinition {
  id: number;
  application_id: number;
  tenant_id: number;
  name: string;
  is_terminal: boolean;
  is_rejection_state: boolean;
  is_initial: boolean;
}

export interface TransitionRule {
  id: number;
  application_id: number;
  tenant_id: number;
  from_state: string;
  to_state: string;
  condition_expr: string | null;
  requires_approval: boolean;
  approver_role: string | null;
}

export interface InstanceCreationTrigger {
  id: number;
  tenant_id: number;
  source_application_id: number;
  source_state_name: string;
  target_context_object_id: number;
  field_mapping: Record<string, string>;
  created_at: string;
}

export interface Approval {
  id: number;
  application_instance_id: number;
  transition_rule_id: number;
  approved_by_user_id: number;
  decision: string;
  approved_at: string;
}

export interface RoleRecord {
  id: number;
  tenant_id: number;
  name: string;
  description: string | null;
}

export interface UserRecord {
  id: number;
  tenant_id: number;
  email: string;
  role: string;
  source: string;
}

export interface LLMConfig {
  id: number;
  tenant_id: number;
  provider: string;
  model: string;
  api_key_last_4: string | null;
  base_url: string | null;
  max_output_tokens: number | null;
  max_citations: number | null;
}

export interface ApplicationUsage {
  application_id: number;
  call_count: number;
  total_input_tokens: number;
  total_output_tokens: number;
  total_estimated_cost_usd: number;
}

export interface ReasoningSchedule {
  tenant_id: number;
  enabled: boolean;
  hour: number;
  minute: number;
}

export interface ReasoningJobRun {
  id: number;
  trigger: "scheduled" | "manual" | "extraction";
  started_at: string;
  finished_at: string | null;
  candidates_checked: number;
  insights_created: number;
  insights_rejected: number;
  status: "running" | "completed" | "failed";
  error_summary: string | null;
}

export interface ReasoningJobRunLogEntry {
  at: string;
  status: "created" | "rejected" | "error";
  check_label: string;
  message: string;
  detail?: string | null;
  // status === "created"
  severity?: string;
  insight_id?: number;
  // status === "rejected"
  category_label?: string;
  ai_said?: string | null;
  we_verified?: string | null;
  why_it_failed?: string;
  // status === "created" | "rejected"
  evidence?: string[];
}

export interface ReasoningJobRunDetail extends ReasoningJobRun {
  log: ReasoningJobRunLogEntry[];
}

export interface ReasoningSweepEstimate {
  pending_checks: number;
  estimated_input_tokens: number;
  max_output_tokens_per_check: number | null;
  typical_output_tokens_per_check: number | null;
}

export interface InstanceUsage {
  application_instance_id: number;
  call_count: number;
  total_input_tokens: number;
  total_output_tokens: number;
  total_estimated_cost_usd: number;
}

export interface ConnectorObjectType {
  key: string;
  label: string;
}

export interface ConnectorType {
  type: string;
  label: string;
  object_types: ConnectorObjectType[];
}

export interface ConnectorRecord {
  id: number;
  tenant_id: number;
  name: string;
  type: string;
  created_at: string;
}

export interface ConnectorTestResult {
  success: boolean;
  sample_records: Record<string, string>[];
}

export interface ConnectorBrowseResult {
  object_type: string;
  records: Record<string, string | number | null>[];
}

export interface ContextObjectRecord {
  id: number;
  tenant_id: number;
  name: string;
  identity_key: string;
  source_type: "application" | "connector";
  source_id: number;
  source_object_type: string | null;
  status: string;
  review_role_label: string | null;
  self_reasoning_prompt: string | null;
}

export interface RelationshipRecord {
  id: number;
  tenant_id: number;
  context_object_id: number;
  related_object_name: string;
  join_condition: string;
  traverse_condition: string | null;
  confirmed_at: string | null;
  suggested_by: "admin" | "ai";
  confidence: number | null;
  reasoning_prompt: string | null;
}

export interface RelationshipPreview {
  source_record: Record<string, string>;
  related_records: Record<string, string>[];
}

export interface InsightResolutionTrigger {
  id: number;
  tenant_id: number;
  source_context_object_id: number;
  target_context_object_id: number;
  field_mapping: Record<string, string>;
  created_at: string;
}

export interface ContextObjectAttributeRecord {
  attribute_name: string;
  description: string | null;
}

export interface RelationshipPromptTest {
  answer: string;
  related_records: Record<string, string>[];
  input_tokens: number | null;
  output_tokens: number | null;
}

export interface InsightCitation {
  source: string;
  field: string;
  value: string;
}

export interface InsightComputation {
  operation: string;
  operands: string[];
  result: number;
}

export interface InsightRecord {
  id: number;
  tenant_id: number;
  context_object_id: number;
  relationship_id: number;
  source_record_id: string;
  insight_type: "comparison" | "duplicate";
  claim: string;
  severity: "high" | "medium" | "low";
  citations: InsightCitation[];
  computation: InsightComputation | null;
  status: "open" | "resolved" | "disputed" | "superseded";
  created_at: string;
  authorized_roles: string[];
}

export interface InsightDraftPayload {
  claim: string;
  severity: string;
  citations: InsightCitation[];
  computation: InsightComputation | null;
}

export type GenerateInsightResult =
  | { verified: true; insight: InsightRecord }
  | { verified: false; reason: string; draft?: InsightDraftPayload };

export interface InsightCitationDetail {
  source: string;
  field: string;
  value: string;
  description: string | null;
}

export interface RelatedRecordGroup {
  context_object_name: string;
  records: Record<string, string | number>[];
}

export interface InsightDetailRecord {
  id: number;
  tenant_id: number;
  context_object_id: number;
  relationship_id: number;
  source_record_id: string;
  insight_type: "comparison" | "duplicate";
  claim: string;
  severity: "high" | "medium" | "low";
  citations: InsightCitationDetail[];
  computation: InsightComputation | null;
  status: "open" | "resolved" | "disputed" | "superseded";
  created_at: string;
  reasoning_prompt: string | null;
  source_context_object_name: string;
  source_record: Record<string, string | number>;
  related_records: RelatedRecordGroup[];
  authorized_roles: string[];
}

export interface NotificationRecord {
  id: number;
  insight_id: number;
  identity_field_id: number | null;
  role_label: string;
  raw_value: string;
  recipient_name: string | null;
  recipient_email: string | null;
  matched_directory: boolean;
  channel: string;
  sent: boolean;
  created_at: string;
}

export interface AskCitation {
  application_document_id: number;
  filename: string;
  chunk_index: number;
  excerpt: string;
}

export interface AskResponse {
  answer: string;
  citations: AskCitation[];
  warning: string;
}

export interface ApplicationDocumentWithChunkCount {
  id: number;
  filename: string;
  content_type: string | null;
  uploaded_at: string;
  application_id: number;
  application_name: string;
  application_instance_id: number;
  chunk_count: number;
}

// ---- API calls ----

export const api = {
  login: (email: string, password: string) =>
    request<LoginResponse>("/auth/login", {
      method: "POST",
      body: JSON.stringify({ email, password }),
    }),
  me: () => request<CurrentUser>("/auth/me"),

  listApplications: () => request<Application[]>("/applications"),
  createApplication: (data: { name: string; description?: string }) =>
    request<Application>("/applications", { method: "POST", body: JSON.stringify(data) }),
  publishApplication: (applicationId: number) =>
    request<Application>(`/applications/${applicationId}/publish`, { method: "POST" }),

  listFields: (applicationId: number) =>
    request<FieldDefinition[]>(`/applications/${applicationId}/fields`),
  createField: (
    applicationId: number,
    data: {
      standard_field_id?: number;
      field_name?: string;
      field_type?: string;
      is_required?: boolean;
      is_duplicate_match_field?: boolean;
      extraction_prompt?: string;
    }
  ) =>
    request<FieldDefinition>(`/applications/${applicationId}/fields`, {
      method: "POST",
      body: JSON.stringify(data),
    }),
  updateField: (
    applicationId: number,
    fieldId: number,
    data: {
      field_name?: string;
      field_type?: string;
      is_required?: boolean;
      extraction_prompt?: string;
    }
  ) =>
    request<FieldDefinition>(`/applications/${applicationId}/fields/${fieldId}`, {
      method: "PATCH",
      body: JSON.stringify(data),
    }),
  testExtraction: (applicationId: number, file: File) => {
    const formData = new FormData();
    formData.append("file", file);
    return request<TestExtractionResult>(`/applications/${applicationId}/test-extraction`, {
      method: "POST",
      body: formData,
    });
  },

  listStandardFields: () => request<StandardField[]>("/standard-fields"),
  createStandardField: (data: { name: string; field_type: string; description?: string }) =>
    request<StandardField>("/standard-fields", { method: "POST", body: JSON.stringify(data) }),

  listStates: (applicationId: number) =>
    request<StateDefinition[]>(`/applications/${applicationId}/states`),
  createState: (
    applicationId: number,
    data: { name: string; is_terminal?: boolean; is_rejection_state?: boolean; is_initial?: boolean }
  ) =>
    request<StateDefinition>(`/applications/${applicationId}/states`, {
      method: "POST",
      body: JSON.stringify(data),
    }),
  updateState: (
    applicationId: number,
    stateId: number,
    data: { is_terminal?: boolean; is_rejection_state?: boolean; is_initial?: boolean }
  ) =>
    request<StateDefinition>(`/applications/${applicationId}/states/${stateId}`, {
      method: "PATCH",
      body: JSON.stringify(data),
    }),
  deleteState: (applicationId: number, stateId: number) =>
    request<void>(`/applications/${applicationId}/states/${stateId}`, { method: "DELETE" }),

  listTransitions: (applicationId: number) =>
    request<TransitionRule[]>(`/applications/${applicationId}/transitions`),
  createTransition: (
    applicationId: number,
    data: {
      from_state: string;
      to_state: string;
      condition_expr?: string;
      requires_approval?: boolean;
      approver_role?: string;
    }
  ) =>
    request<TransitionRule>(`/applications/${applicationId}/transitions`, {
      method: "POST",
      body: JSON.stringify(data),
    }),
  updateTransition: (
    applicationId: number,
    transitionId: number,
    data: {
      from_state?: string;
      to_state?: string;
      condition_expr?: string;
      requires_approval?: boolean;
      approver_role?: string;
    }
  ) =>
    request<TransitionRule>(`/applications/${applicationId}/transitions/${transitionId}`, {
      method: "PATCH",
      body: JSON.stringify(data),
    }),
  deleteTransition: (applicationId: number, transitionId: number) =>
    request<void>(`/applications/${applicationId}/transitions/${transitionId}`, {
      method: "DELETE",
    }),

  listCreationTriggers: (applicationId: number) =>
    request<InstanceCreationTrigger[]>(`/applications/${applicationId}/creation-triggers`),
  createCreationTrigger: (
    applicationId: number,
    data: { source_state_name: string; target_context_object_id: number; field_mapping: Record<string, string> }
  ) =>
    request<InstanceCreationTrigger>(`/applications/${applicationId}/creation-triggers`, {
      method: "POST",
      body: JSON.stringify(data),
    }),
  deleteCreationTrigger: (applicationId: number, triggerId: number) =>
    request<void>(`/applications/${applicationId}/creation-triggers/${triggerId}`, {
      method: "DELETE",
    }),

  listInstances: (applicationId: number) =>
    request<ApplicationInstance[]>(`/applications/${applicationId}/instances`),
  createInstance: (
    applicationId: number,
    isTest = false,
    fieldValues?: Record<string, string>
  ) =>
    request<ApplicationInstance>(`/applications/${applicationId}/instances`, {
      method: "POST",
      body: JSON.stringify({ is_test: isTest, field_values: fieldValues }),
    }),
  listAllInstances: (applicationId?: number) =>
    request<InstanceWithApplication[]>(
      applicationId ? `/instances?application_id=${applicationId}` : "/instances"
    ),
  listPendingApprovals: () => request<PendingApproval[]>("/approvals/pending"),

  listDocuments: (applicationId: number, instanceId: number) =>
    request<ApplicationDocument[]>(
      `/applications/${applicationId}/instances/${instanceId}/documents`
    ),
  // request<T>() always parses the response as JSON — no good for raw file
  // bytes, so this fetches directly (same auth header, since the content
  // endpoint is behind the same bearer-token auth as everything else and
  // <iframe>/<img> src can't carry custom headers on their own).
  fetchDocumentBlob: async (applicationId: number, instanceId: number, documentId: number): Promise<Blob> => {
    const token = getToken();
    const headers = new Headers();
    if (token) headers.set("Authorization", `Bearer ${token}`);
    const res = await fetch(
      `${API_URL}/applications/${applicationId}/instances/${instanceId}/documents/${documentId}/content`,
      { headers }
    );
    if (!res.ok) throw new ApiError(res.status, res.statusText);
    return res.blob();
  },
  uploadDocument: (
    applicationId: number,
    instanceId: number,
    file: File,
    skipExtraction = false
  ) => {
    const formData = new FormData();
    formData.append("file", file);
    const query = skipExtraction ? "?skip_extraction=true" : "";
    return request<ApplicationDocument>(
      `/applications/${applicationId}/instances/${instanceId}/documents${query}`,
      { method: "POST", body: formData }
    );
  },

  listExtractedFields: (applicationId: number, instanceId: number) =>
    request<ExtractedFieldRecord[]>(
      `/applications/${applicationId}/instances/${instanceId}/fields`
    ),
  runExtraction: (applicationId: number, instanceId: number) =>
    request<ExtractedFieldRecord[]>(
      `/applications/${applicationId}/instances/${instanceId}/extract`,
      { method: "POST" }
    ),

  setInstanceState: (applicationId: number, instanceId: number, state: string) =>
    request<ApplicationInstance>(
      `/applications/${applicationId}/instances/${instanceId}/state`,
      { method: "PATCH", body: JSON.stringify({ state }) }
    ),
  advanceInstance: (applicationId: number, instanceId: number) =>
    request<ApplicationInstance>(
      `/applications/${applicationId}/instances/${instanceId}/advance`,
      { method: "POST" }
    ),
  getPendingTransition: (applicationId: number, instanceId: number) =>
    request<TransitionRule | null>(
      `/applications/${applicationId}/instances/${instanceId}/pending-transition`
    ),
  approveInstance: (applicationId: number, instanceId: number) =>
    request<Approval>(`/applications/${applicationId}/instances/${instanceId}/approve`, {
      method: "POST",
    }),
  rejectInstance: (applicationId: number, instanceId: number) =>
    request<Approval>(`/applications/${applicationId}/instances/${instanceId}/reject`, {
      method: "POST",
    }),
  listInstanceApprovals: (applicationId: number, instanceId: number) =>
    request<Approval[]>(`/applications/${applicationId}/instances/${instanceId}/approvals`),
  cancelInstance: (applicationId: number, instanceId: number) =>
    request<ApplicationInstance>(`/applications/${applicationId}/instances/${instanceId}/cancel`, {
      method: "POST",
    }),

  listRoles: () => request<RoleRecord[]>("/roles"),
  createRole: (data: { name: string; description?: string }) =>
    request<RoleRecord>("/roles", { method: "POST", body: JSON.stringify(data) }),

  listUsers: () => request<UserRecord[]>("/users"),
  createUser: (data: { email: string; password: string; role: string }) =>
    request<UserRecord>("/users", { method: "POST", body: JSON.stringify(data) }),
  updateUserRole: (userId: number, role: string) =>
    request<UserRecord>(`/users/${userId}/role`, {
      method: "PATCH",
      body: JSON.stringify({ role }),
    }),
  updateUserPassword: (userId: number, password: string) =>
    request<UserRecord>(`/users/${userId}/password`, {
      method: "PATCH",
      body: JSON.stringify({ password }),
    }),

  getLlmConfig: () => request<LLMConfig>("/llm-config"),
  setLlmConfig: (data: {
    provider: string;
    model: string;
    api_key?: string;
    base_url?: string;
    max_output_tokens?: number | null;
    max_citations?: number | null;
  }) => request<LLMConfig>("/llm-config", { method: "PUT", body: JSON.stringify(data) }),

  getReasoningSchedule: () => request<ReasoningSchedule>("/reasoning-job/schedule"),
  setReasoningSchedule: (data: { enabled: boolean; hour: number; minute: number }) =>
    request<ReasoningSchedule>("/reasoning-job/schedule", { method: "PUT", body: JSON.stringify(data) }),
  listReasoningJobRuns: () => request<ReasoningJobRun[]>("/reasoning-job/runs"),
  getReasoningJobRun: (runId: number) => request<ReasoningJobRunDetail>(`/reasoning-job/runs/${runId}`),
  getReasoningSweepEstimate: () => request<ReasoningSweepEstimate>("/reasoning-job/estimate"),
  runReasoningJobNow: () => request<{ status: string }>("/reasoning-job/run-now", { method: "POST" }),

  getApplicationUsage: (applicationId: number) =>
    request<ApplicationUsage>(`/applications/${applicationId}/usage`),
  getInstanceUsage: (applicationId: number, instanceId: number) =>
    request<InstanceUsage>(`/applications/${applicationId}/instances/${instanceId}/usage`),

  listConnectorTypes: () => request<ConnectorType[]>("/connectors/types"),
  listConnectors: () => request<ConnectorRecord[]>("/connectors"),
  getConnector: (connectorId: number) => request<ConnectorRecord>(`/connectors/${connectorId}`),
  createConnector: (data: { name: string; type: string }) =>
    request<ConnectorRecord>("/connectors", { method: "POST", body: JSON.stringify(data) }),
  updateConnector: (connectorId: number, data: { name: string }) =>
    request<ConnectorRecord>(`/connectors/${connectorId}`, { method: "PATCH", body: JSON.stringify(data) }),
  getAvailableConnectorAttributes: (connectorId: number, objectType: string) =>
    request<string[]>(`/connectors/${connectorId}/available-attributes?object_type=${encodeURIComponent(objectType)}`),
  getConnectorAttributes: (connectorId: number, objectType: string) =>
    request<string[]>(`/connectors/${connectorId}/attributes?object_type=${encodeURIComponent(objectType)}`),
  setConnectorAttributes: (connectorId: number, objectType: string, attributeNames: string[]) =>
    request<string[]>(`/connectors/${connectorId}/attributes?object_type=${encodeURIComponent(objectType)}`, {
      method: "PUT",
      body: JSON.stringify({ attribute_names: attributeNames }),
    }),
  testConnector: (connectorId: number, objectType: string) =>
    request<ConnectorTestResult>(`/connectors/${connectorId}/test?object_type=${encodeURIComponent(objectType)}`, {
      method: "POST",
    }),
  browseConnector: (connectorId: number, objectType: string) =>
    request<ConnectorBrowseResult>(`/connectors/${connectorId}/browse?object_type=${encodeURIComponent(objectType)}`),

  listContextObjects: () => request<ContextObjectRecord[]>("/context-objects"),
  getContextObject: (contextObjectId: number) =>
    request<ContextObjectRecord>(`/context-objects/${contextObjectId}`),
  createContextObject: (data: {
    name: string;
    identity_key: string;
    source_type: "application" | "connector";
    source_id: number;
    source_object_type?: string;
  }) => request<ContextObjectRecord>("/context-objects", { method: "POST", body: JSON.stringify(data) }),
  updateContextObject: (
    contextObjectId: number,
    data: { name?: string; identity_key?: string; review_role_label?: string; self_reasoning_prompt?: string }
  ) =>
    request<ContextObjectRecord>(`/context-objects/${contextObjectId}`, {
      method: "PATCH",
      body: JSON.stringify(data),
    }),
  getAvailableContextObjectAttributes: (contextObjectId: number) =>
    request<string[]>(`/context-objects/${contextObjectId}/available-attributes`),
  getContextObjectAttributes: (contextObjectId: number) =>
    request<ContextObjectAttributeRecord[]>(`/context-objects/${contextObjectId}/attributes`),
  setContextObjectAttributes: (
    contextObjectId: number,
    attributes: { attribute_name: string; description?: string | null }[]
  ) =>
    request<ContextObjectAttributeRecord[]>(`/context-objects/${contextObjectId}/attributes`, {
      method: "PUT",
      body: JSON.stringify({ attributes }),
    }),

  listRelationships: (contextObjectId: number) =>
    request<RelationshipRecord[]>(`/context-objects/${contextObjectId}/relationships`),
  createRelationship: (
    contextObjectId: number,
    data: {
      related_object_name: string;
      join_condition: string;
      traverse_condition?: string;
      reasoning_prompt?: string;
    }
  ) =>
    request<RelationshipRecord>(`/context-objects/${contextObjectId}/relationships`, {
      method: "POST",
      body: JSON.stringify(data),
    }),
  suggestRelationships: (contextObjectId: number) =>
    request<RelationshipRecord[]>(`/context-objects/${contextObjectId}/relationships/suggest`, {
      method: "POST",
    }),
  confirmRelationship: (relationshipId: number) =>
    request<RelationshipRecord>(`/relationships/${relationshipId}/confirm`, { method: "PATCH" }),
  updateRelationship: (relationshipId: number, data: { reasoning_prompt: string | null }) =>
    request<RelationshipRecord>(`/relationships/${relationshipId}`, {
      method: "PATCH",
      body: JSON.stringify(data),
    }),
  deleteRelationship: (relationshipId: number) =>
    request<void>(`/relationships/${relationshipId}`, { method: "DELETE" }),
  previewRelationship: (contextObjectId: number, relationshipId: number, sourceRecordId: string | number) =>
    request<RelationshipPreview>(
      `/context-objects/${contextObjectId}/relationships/${relationshipId}/preview?${sourceRecordParam(sourceRecordId)}`
    ),
  testRelationshipPrompt: (contextObjectId: number, relationshipId: number, sourceRecordId: string | number) =>
    request<RelationshipPromptTest>(
      `/context-objects/${contextObjectId}/relationships/${relationshipId}/test-prompt?${sourceRecordParam(sourceRecordId)}`,
      { method: "POST" }
    ),
  estimateRelationshipPrompt: (contextObjectId: number, relationshipId: number, sourceRecordId: string | number) =>
    request<{ estimated_input_tokens: number | null }>(
      `/context-objects/${contextObjectId}/relationships/${relationshipId}/estimate-prompt?${sourceRecordParam(sourceRecordId)}`
    ),
  getSampleRecords: (contextObjectId: number) =>
    request<Record<string, string | number>[]>(`/context-objects/${contextObjectId}/sample-records`),
  generateInsight: (contextObjectId: number, relationshipId: number, sourceRecordId: string | number) =>
    request<GenerateInsightResult>(
      `/context-objects/${contextObjectId}/relationships/${relationshipId}/generate-insight?${sourceRecordParam(sourceRecordId)}`,
      { method: "POST" }
    ),
  generateSelfInsight: (contextObjectId: number, sourceRecordId: string | number) =>
    request<GenerateInsightResult>(
      `/context-objects/${contextObjectId}/generate-self-insight?${sourceRecordParam(sourceRecordId)}`,
      { method: "POST" }
    ),
  askQuestion: (
    question: string,
    scope: { contextObjectId?: number; applicationInstanceId?: number } = {}
  ) =>
    request<AskResponse>("/ask", {
      method: "POST",
      body: JSON.stringify({
        question,
        context_object_id: scope.contextObjectId,
        application_instance_id: scope.applicationInstanceId,
      }),
    }),
  listApplicationDocuments: () =>
    request<ApplicationDocumentWithChunkCount[]>("/application-documents"),

  listInsightTriggers: (contextObjectId: number) =>
    request<InsightResolutionTrigger[]>(`/context-objects/${contextObjectId}/insight-triggers`),
  createInsightTrigger: (
    contextObjectId: number,
    data: { target_context_object_id: number; field_mapping: Record<string, string> }
  ) =>
    request<InsightResolutionTrigger>(`/context-objects/${contextObjectId}/insight-triggers`, {
      method: "POST",
      body: JSON.stringify(data),
    }),
  deleteInsightTrigger: (contextObjectId: number, triggerId: number) =>
    request<void>(`/context-objects/${contextObjectId}/insight-triggers/${triggerId}`, {
      method: "DELETE",
    }),

  listInsights: (statusFilter?: string) =>
    request<InsightRecord[]>(`/insights${statusFilter ? `?status_filter=${statusFilter}` : ""}`),
  resolveInsight: (insightId: number, status: "resolved" | "disputed") =>
    request<InsightRecord>(`/insights/${insightId}/resolve`, {
      method: "PATCH",
      body: JSON.stringify({ status }),
    }),
  escalateInsight: (insightId: number) =>
    request<NotificationRecord[]>(`/insights/${insightId}/escalate`, { method: "POST" }),
  getInsightNotifications: (insightId: number) =>
    request<NotificationRecord[]>(`/insights/${insightId}/notifications`),
  getInsightDetail: (insightId: number) =>
    request<InsightDetailRecord>(`/insights/${insightId}/detail`),

  getBlockingInsights: (applicationId: number, instanceId: number) =>
    request<InsightRecord[]>(
      `/applications/${applicationId}/instances/${instanceId}/blocking-insights`
    ),
};
