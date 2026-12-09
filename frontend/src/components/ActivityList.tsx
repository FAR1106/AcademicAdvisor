import { EmptyState } from "@/components/ui";
import { formatDate } from "@/lib/utils";
import type { AuditEntry } from "@/types";

const ACTION_TEXT: Record<string, string> = {
  "dataset.upload": "Uploaded a dataset file",
  "dataset.validate": "Validated a dataset",
  "dataset.version_created": "Created a dataset version",
  "dataset.indexed": "Retrieval index built and verified",
  "dataset.index_failed": "Indexing failed",
  "dataset.publish": "Published a dataset version",
  "dataset.rollback": "Rolled back to an earlier dataset version",
  "dataset.reindex": "Started re-indexing a dataset version",
  "dataset.version_deleted": "Deleted a dataset version",
  "student.registered": "A student registered",
  "student.activated": "Reactivated a student",
  "student.deactivated": "Deactivated a student",
  "institution.registered": "Institution registered",
  "institution.approved": "Institution approved",
  "institution.rejected": "Institution rejected",
  "institution.suspended": "Institution suspended",
  "institution.updated": "Institution updated by the platform",
  "institution.created_by_platform": "Institution created by the platform",
  "institution.settings_updated": "Updated institution settings",
  "model.configuration_updated": "Updated model configuration",
  "adapter.training_requested": "Requested LoRA adapter training",
  "adapter.activated": "Activated a LoRA adapter",
  "evaluation.run_started": "Started a benchmark run",
  "user.password_changed": "Changed their password",
  "auth.login": "Signed in",
  "auth.login_failed": "Failed sign-in attempt",
  "auth.demo_login": "Started a demo session",
  "auth.password_reset_requested": "Requested a password reset",
  "auth.password_reset": "Reset their password",
  "student.registration_started": "A student started registering",
  "college.registration_requested": "A college applied to join",
  "college.registration_approved": "Approved a college application",
  "college.registration_rejected": "Rejected a college application",
  "college_admin.activated": "Reactivated a college admin",
  "college_admin.deactivated": "Deactivated a college admin",
  "demo.reset": "Reset the demo data",
};

function detailText(entry: AuditEntry): string | null {
  const d = entry.details;
  if (!d) return null;
  const parts: string[] = [];
  if (d.filename) parts.push(String(d.filename));
  if (d.version_number) parts.push(`version ${d.version_number}`);
  if (d.courses) parts.push(`${d.courses} courses`);
  if (d.valid_records) parts.push(`${d.valid_records} valid records`);
  if (d.status) parts.push(String(d.status).replace(/_/g, " "));
  if (typeof d.embedded === "number") parts.push(`${d.embedded} embedded, ${d.reused ?? 0} reused`);
  if (d.error) parts.push(String(d.error));
  if (d.institution_name) parts.push(String(d.institution_name));
  if (d.reason) parts.push(`reason: ${String(d.reason)}`);
  return parts.length ? parts.join(" - ") : null;
}

export function ActivityList({ entries }: { entries: AuditEntry[] }) {
  if (!entries.length) return <EmptyState title="No activity yet" description="Uploads, publications and other administrative actions appear here." />;
  return (
    <ul className="divide-y divide-border/40">
      {entries.map((e) => {
        const failed = e.action.includes("failed") || e.action.includes("rejected") || e.action.includes("deactivated");
        return (
          <li key={e.id} className="flex items-start gap-3 py-2.5">
            <span className={`mt-[7px] h-1.5 w-1.5 shrink-0 rounded-full ${failed ? "bg-danger" : e.action.includes("rollback") || e.action.includes("suspended") ? "bg-warn" : "bg-accent"}`} aria-hidden />
            <div className="min-w-0 flex-1">
              <p className="text-sm text-fg">{ACTION_TEXT[e.action] ?? e.action}</p>
              <p className="truncate text-[12.5px] text-muted">{[e.user, detailText(e)].filter(Boolean).join(" - ") || "System"}</p>
            </div>
            <time className="num shrink-0 text-[12.5px] text-muted" dateTime={e.created_at}>{formatDate(e.created_at)}</time>
          </li>
        );
      })}
    </ul>
  );
}
