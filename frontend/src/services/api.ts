import axios, { type AxiosRequestConfig } from "axios";
import type {
  AdapterView, AuditEntry, ChatMessage, ChatSessionSummary, DatasetVersion, EvalRun, EvalRunDetail, EvalResult, MappingTarget,
  ModelStatus, NormalisedPreview, Portal, TrainingRecord, Upload, User, ValidationReport,
} from "@/types";

/* The access token is kept in memory only. The refresh token is an httpOnly cookie the
   page cannot read; POST /auth/refresh exchanges it for a new access token (on page load,
   and whenever an access token expires). */
let accessToken: string | null = null;
try {
  localStorage.removeItem("academicadvisor.token"); // left by earlier versions that stored the token in localStorage
} catch {
  /* storage unavailable */
}
export const tokenStore = {
  get: () => accessToken,
  set: (token: string) => { accessToken = token; },
  clear: () => { accessToken = null; },
};

export const http = axios.create({ baseURL: "/api", timeout: 60_000, withCredentials: true });

http.interceptors.request.use((config) => {
  if (accessToken) config.headers.Authorization = `Bearer ${accessToken}`;
  return config;
});

let onSessionEnded: (() => void) | null = null;
let onSessionRefreshed: ((user: User) => void) | null = null;
export function setSessionHandlers(handlers: { ended: () => void; refreshed: (user: User) => void }) {
  onSessionEnded = handlers.ended;
  onSessionRefreshed = handlers.refreshed;
}

let refreshing: Promise<AuthResponse | null> | null = null;

/** One refresh at a time: concurrent callers (several 401s, or React StrictMode) share the same request. */
export function refreshSession(): Promise<AuthResponse | null> {
  if (!refreshing) {
    refreshing = axios.post<AuthResponse>("/api/auth/refresh", undefined, { withCredentials: true, timeout: 15_000 })
      .then((r) => { accessToken = r.data.access_token; onSessionRefreshed?.(r.data.user); return r.data; })
      .catch(() => { accessToken = null; return null; })
      .finally(() => { setTimeout(() => { refreshing = null; }, 0); });
  }
  return refreshing;
}

const NO_RETRY = ["/auth/login", "/auth/refresh", "/auth/logout", "/auth/demo-login", "/auth/register", "/auth/verify-email",
  "/auth/forgot-password", "/auth/reset-password", "/auth/resend-verification"];

http.interceptors.response.use(
  (r) => r,
  async (error) => {
    const config = error?.config as (AxiosRequestConfig & { _retried?: boolean }) | undefined;
    const url = config?.url ?? "";
    if (error?.response?.status === 401 && config && !config._retried && !NO_RETRY.some((p) => url.includes(p))) {
      config._retried = true;
      const refreshed = await refreshSession();
      if (refreshed) return http(config);
      onSessionEnded?.();
    }
    return Promise.reject(error);
  },
);

const get = <T>(url: string, params?: object) => http.get<T>(url, { params }).then((r) => r.data);
const post = <T>(url: string, body?: unknown) => http.post<T>(url, body).then((r) => r.data);
const patch = <T>(url: string, body?: unknown) => http.patch<T>(url, body).then((r) => r.data);
const del = (url: string) => http.delete(url).then(() => undefined);

export interface AuthResponse { access_token: string; user: User; expires_in?: number }
export interface DeliveryInfo { delivery: "smtp" | "outbox"; delivery_note?: string }
export interface PublicInstitution { id: number; name: string; allowed_email_domains: string[]; require_student_id: boolean; is_demo: boolean }
export interface StudentRegistrationBody { institution_id: number; full_name: string; email: string; password: string; student_number?: string }
export const INSTITUTION_TYPES = ["University", "College", "Community college", "Institute of technology", "School of medicine",
  "Business school", "Other"] as const;
export type InstitutionType = (typeof INSTITUTION_TYPES)[number];
export interface CollegeAdminRegistrationBody {
  admin_full_name: string; designation: string; email: string; phone?: string; password: string; institution_name: string;
  institution_type: InstitutionType; website: string; country: string; address: string;
  allowed_email_domains: string[]; verification_notes?: string;
}
export interface AdminAccount {
  id: number; full_name: string; email: string; is_active: boolean; is_demo: boolean; status: "invited" | "active" | "inactive";
  designation: string | null; created_at: string; last_login_at: string | null;
}
export interface RegistrationRequest {
  id: number; status: "pending" | "approved" | "rejected"; institution_name: string; institution_type: string | null; website: string | null;
  address: string | null; city: string | null;
  country: string | null; allowed_email_domains: string[]; admin_full_name: string; admin_email: string; designation: string;
  phone: string | null; verification_notes: string | null; email_verified: boolean; review_reason: string | null;
  institution_id: number | null; created_at: string; reviewed_at: string | null;
}
export interface CollegeStatusRow {
  institution: { id: number; name: string; status: string; is_demo: boolean };
  dataset: { published_version_number: number | null; course_count: number; validation_status: string | null; latest_version_number: number | null; latest_status: string | null; indexing: number };
  index: { status: string; vectors: number };
  adapter: { version_number: number | null; freshness: "current" | "outdated" | null; model: string | null; installed: boolean; training: number };
}
export interface CourseListItem {
  course_code: string; course_title: string | null; credits: string | null; department: string | null;
  academic_period: string | null; prerequisite_count: number;
}
export interface RequisiteView {
  items: { course_code: string; relationship_type: string; group_id: number | null; in_catalog: boolean }[];
  structure: "none" | "unspecified" | "structured";
  groups: { group_id: number; courses: string[]; type: "one_of" | "required" }[];
}
export interface CourseDetail {
  course_code: string; course_title: string | null; description: string | null; credits: string | null; department: string | null;
  academic_period: string | null; prerequisite_text: string | null; corequisite_text: string | null;
  prerequisites: RequisiteView; corequisites: RequisiteView; required_by: { course_code: string; course_title: string | null }[];
  extra: Record<string, string>; missing_fields: string[]; source_record: string;
}
export interface PlatformInstitution {
  id: number; name: string; slug: string; status: string; is_demo: boolean; require_student_id: boolean; allowed_email_domains: string[];
  institution_type: string | null; website: string | null; country: string | null; address: string | null;
  created_at: string; approved_at: string | null; last_activity_at: string | null;
  student_count: number; admins: AdminAccount[]; published_courses: number; published_version_number: number | null;
}
export interface InstitutionDetail extends Omit<PlatformInstitution, "published_courses" | "published_version_number"> {
  status_overview: CollegeStatusRow | null; application: RegistrationRequest | null;
  recent_activity: (AuditEntry & { institution: string | null })[];
}
export interface InstitutionUpdateBody {
  name?: string; institution_type?: string; website?: string; country?: string; address?: string;
  allowed_email_domains?: string[]; require_student_id?: boolean;
}

export const api = {
  // auth
  login: (email: string, password: string, portal: Portal) => post<AuthResponse>("/auth/login", { email, password, portal }),
  demoStatus: () => get<{ enabled: boolean; roles: Partial<Record<Portal, boolean>>; message: string | null; college?: string | null }>("/auth/demo-status"),
  demoLogin: (role: Portal) => post<AuthResponse>("/auth/demo-login", { role }),
  logout: () => post("/auth/logout"),
  registerStudent: (body: StudentRegistrationBody) => post<{ status: string; email: string } & DeliveryInfo>("/auth/register/student", body),
  registerCollegeAdmin: (body: CollegeAdminRegistrationBody) =>
    post<{ status: string; email: string; request_id: number } & DeliveryInfo>("/auth/register/college-admin", body),
  verifyEmail: (email: string, code: string, purpose: "student" | "college_admin") =>
    post<{ status: "verified" | "pending_review"; message?: string } & Partial<AuthResponse>>("/auth/verify-email", { email, code, purpose }),
  resendVerification: (email: string, purpose: "student" | "college_admin") => post<DeliveryInfo>("/auth/resend-verification", { email, purpose }),
  forgotPassword: (email: string) => post<{ message: string } & DeliveryInfo>("/auth/forgot-password", { email }),
  resetPassword: (token: string, password: string) =>
    post<{ status: "password_reset" | "invitation_accepted"; message: string; portal: Portal }>("/auth/reset-password", { token, password }),
  me: () => get<User>("/auth/me"),
  updateProfile: (body: { full_name?: string; current_password?: string; new_password?: string }) => patch<User>("/auth/me", body),

  // institutions
  publicInstitutions: () => get<PublicInstitution[]>("/institutions/public"),

  // platform
  platformInstitutions: () => get<PlatformInstitution[]>("/platform/institutions"),
  createInstitution: (body: {
    institution_name: string; institution_type: string; website?: string; country?: string; address?: string; allowed_email_domains: string[];
    require_student_id: boolean; admin_full_name: string; admin_email: string; designation?: string;
  }) => post<PlatformInstitution & { admin: AdminAccount; invitation_delivery: string }>("/platform/institutions", body),
  institution: (id: number) => get<InstitutionDetail>(`/platform/institutions/${id}`),
  inviteAdmin: (id: number, body: { full_name: string; email: string; designation?: string }) =>
    post<AdminAccount & { invitation_delivery: string }>(`/platform/institutions/${id}/admins`, body),
  resendInvitation: (userId: number) => post<{ invitation_delivery: string }>(`/platform/admins/${userId}/resend-invitation`),
  institutionDecision: (id: number, action: "approve" | "reject" | "suspend") => post(`/platform/institutions/${id}/${action}`, {}),
  updatePlatformInstitution: (id: number, body: InstitutionUpdateBody) => patch(`/platform/institutions/${id}`, body),
  registrationRequests: (status?: string) =>
    get<{ items: RegistrationRequest[]; restricted: boolean; message?: string }>("/platform/registration-requests", { status }),
  decideRequest: (id: number, action: "approve" | "reject", reason?: string) => post(`/platform/registration-requests/${id}/${action}`, { reason }),
  collegeAdmins: () => get<{ id: number; full_name: string; email: string; is_active: boolean; is_demo: boolean; designation: string | null;
    institution: { id: number; name: string; status: string }; created_at: string; last_login_at: string | null }[]>("/platform/admins"),
  setAdminActive: (id: number, is_active: boolean) => patch(`/platform/admins/${id}`, { is_active }),
  platformUsers: (params: { search?: string; role?: string; page?: number }) => get<{
    total: number; page: number; page_size: number; counts_by_role: Record<string, number>;
    items: { id: number; full_name: string; email: string; role: string; is_active: boolean; is_demo: boolean; email_verified: boolean;
      institution: string | null; created_at: string; last_login_at: string | null }[];
  }>("/platform/users", params),
  platformOverview: () => get<{ colleges: CollegeStatusRow[]; base_model: string; embedding_model: string; ollama_reachable: boolean;
    base_model_installed: boolean }>("/platform/overview"),
  platformAudit: (params: { action?: string; institution_id?: number; limit?: number }) =>
    get<(AuditEntry & { institution: string | null })[]>("/platform/audit", params),
  demoEnvironment: () => get<{ enabled: boolean; colleges: { id: number; name: string; status: string; baseline: boolean }[];
    accounts: { email: string; role: string; is_active: boolean; institution: string | null }[] }>("/platform/demo"),
  resetDemo: () => post<{ removed: Record<string, number> }>("/platform/demo/reset"),
  platformStatus: () => get<{
    database: { ok: boolean; info: string };
    ollama: ModelStatus["ollama"] & { base_model: string; embedding_model: string; base_model_installed: boolean; embedding_model_installed: boolean };
    vector_store: { ok: boolean; collections?: number; path?: string; error?: string };
    system: { cpu_percent: number; cpu_count: number; ram_total_gb: number; ram_used_percent: number };
    counts: { institutions: Record<string, number>; pending_applications: number; users: number; courses: number; chat_messages: number };
    recent_activity: AuditEntry[];
  }>("/platform/status"),

  // catalog
  catalogSummary: () => get<{
    institution: { id: number; name: string };
    dataset: { available: boolean; version_number: number | null; course_count: number; published_at: string | null };
    conversation_count: number; question_count: number;
    recent_sessions: { id: number; title: string; architecture: string; updated_at: string }[];
    suggested_questions: string[];
  }>("/catalog/summary"),
  courses: (params: { search?: string; department?: string; page?: number; page_size?: number }) =>
    get<{ total: number; page: number; page_size: number; items: CourseListItem[] }>("/catalog/courses", params),
  departments: () => get<string[]>("/catalog/departments"),
  course: (code: string) => get<CourseDetail>(`/catalog/courses/${encodeURIComponent(code)}`),

  // chat
  sessions: () => get<ChatSessionSummary[]>("/chat/sessions"),
  session: (id: number) => get<{ id: number; title: string; architecture: string; messages: ChatMessage[] }>(`/chat/sessions/${id}`),
  deleteSession: (id: number) => del(`/chat/sessions/${id}`),
  renameSession: (id: number, title: string) => patch(`/chat/sessions/${id}`, { title }),

  // models
  modelStatus: () => get<ModelStatus>("/models/status"),
  updateModelConfig: (body: Partial<ModelStatus["configuration"]>) => patch("/models/configuration", body),
  adapters: () => get<AdapterView[]>("/models/adapters"),
  trainAdapter: (body: { max_courses: number; epochs: number }) => post<{ adapter_id: number; status: string; log: string }>("/models/adapters/train", body),
  activateAdapter: (id: number) => post(`/models/adapters/${id}/activate`),

  // admin
  adminDashboard: () => get<{
    institution: { id: number; name: string; allowed_email_domains: string[] };
    students: { total: number; active: number };
    questions_asked: number;
    dataset: {
      published_version_number: number | null; course_count: number; validation_status: string | null; published_at: string | null;
      last_upload: { version_number: number; filename: string; uploaded_at: string; publication_status: string; validation_status: string } | null;
    };
    index: ModelStatus["index"];
    architectures: ModelStatus["architectures"];
    active_adapter: AdapterView | null;
    ollama: { reachable: boolean; loaded: ModelStatus["ollama"]["loaded"] };
    recent_activity: AuditEntry[];
  }>("/admin/dashboard"),
  students: (search?: string) => get<{ id: number; full_name: string; email: string; is_active: boolean; email_verified: boolean;
    student_number: string | null; created_at: string; last_login_at: string | null }[]>(
    "/admin/students", { search }),
  setStudentActive: (id: number, is_active: boolean) => patch(`/admin/students/${id}`, { is_active }),
  institutionSettings: () => get<{ id: number; name: string; slug: string; allowed_email_domains: string[]; status: string;
    require_student_id: boolean; is_demo: boolean }>("/admin/institution"),
  updateInstitutionSettings: (body: { name?: string; allowed_email_domains?: string[]; require_student_id?: boolean }) => patch("/admin/institution", body),

  // datasets
  datasetSchema: () => get<{ targets: MappingTarget[]; supported_extensions: string[]; max_upload_size_mb: number }>("/datasets/schema"),
  uploadDataset: (file: File, onProgress: (fraction: number) => void) => {
    const form = new FormData();
    form.append("file", file);
    return http.post<Upload>("/datasets/uploads", form, {
      timeout: 300_000,
      onUploadProgress: (e) => onProgress(e.total ? e.loaded / e.total : 0),
    }).then((r) => r.data);
  },
  validateUpload: (id: number, mapping: Record<string, string>) =>
    http.post<{ report: ValidationReport; preview: NormalisedPreview[]; can_commit: boolean }>(`/datasets/uploads/${id}/validate`, { mapping },
      { timeout: 300_000 }).then((r) => r.data),
  commitUpload: (id: number) => http.post<DatasetVersion>(`/datasets/uploads/${id}/commit`, undefined, { timeout: 600_000 }).then((r) => r.data),
  versions: () => get<DatasetVersion[]>("/datasets/versions"),
  version: (id: number) => get<DatasetVersion & { validation_report?: ValidationReport; mapping?: Record<string, string> }>(`/datasets/versions/${id}`),
  publishVersion: (id: number) => post<{ published_version_id: number; rollback: boolean; adapter_outdated: boolean }>(`/datasets/versions/${id}/publish`),
  reindexVersion: (id: number) => post(`/datasets/versions/${id}/reindex`),
  deleteVersion: (id: number) => del(`/datasets/versions/${id}`),

  // evaluation
  evalQuestions: (per_category: number) => get<{ count: number; questions: { id: string; category: string; question: string; reference_answer: string }[] }>(
    "/evaluation/questions", { per_category }),
  startRun: (body: { architectures: string[]; per_category: number }) => post<EvalRun>("/evaluation/runs", body),
  runs: () => get<EvalRun[]>("/evaluation/runs"),
  run: (id: number) => get<EvalRunDetail>(`/evaluation/runs/${id}`),
  cancelRun: (id: number) => post(`/evaluation/runs/${id}/cancel`),
  reviewResult: (id: number, body: { correctness: number | null; hallucination: boolean | null; notes: string | null }) =>
    post<EvalResult>(`/evaluation/results/${id}/review`, body),
  trainingHistory: () => get<TrainingRecord[]>("/evaluation/training"),
  resources: () => get<{
    cpu_percent: number; cpu_threads: number; ram_total_gb: number; ram_used_gb: number; ram_percent: number;
    ollama_reachable: boolean; loaded_models: ModelStatus["ollama"]["loaded"];
  }>("/evaluation/resources"),
};
