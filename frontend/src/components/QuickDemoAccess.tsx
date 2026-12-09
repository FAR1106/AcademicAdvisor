import { useQuery } from "@tanstack/react-query";
import { Building2, GraduationCap, ShieldCheck } from "lucide-react";
import { useState, type ReactNode } from "react";
import { useNavigate } from "react-router-dom";
import { Alert, Card } from "@/components/ui";
import { homeFor, useAuth } from "@/contexts/AuthContext";
import { errorMessage } from "@/lib/utils";
import { api } from "@/services/api";
import type { Portal } from "@/types";

const OPTIONS: { role: Portal; label: string; text: string; icon: ReactNode }[] = [
  { role: "student", label: "Demo Student", text: "Chat, course explorer and prerequisites", icon: <GraduationCap className="h-4 w-4" /> },
  { role: "college_admin", label: "Demo College Admin", text: "Datasets, students, models, evaluation", icon: <Building2 className="h-4 w-4" /> },
  { role: "super_admin", label: "Demo Super Admin", text: "Colleges, approvals and monitoring", icon: <ShieldCheck className="h-4 w-4" /> },
];

/** Signs in to pre-configured demo accounts through the backend. No credentials exist in the frontend. */
export function QuickDemoAccess() {
  const { demoSignIn } = useAuth();
  const navigate = useNavigate();
  const [busy, setBusy] = useState<Portal | null>(null);
  const [error, setError] = useState<string | null>(null);
  const status = useQuery({ queryKey: ["demo-status"], queryFn: api.demoStatus, retry: false });

  const enter = async (role: Portal) => {
    setBusy(role); setError(null);
    try {
      const user = await demoSignIn(role);
      navigate(homeFor(user.role), { replace: true });
    } catch (e) {
      setError(errorMessage(e, "Demo access failed."));
    } finally {
      setBusy(null);
    }
  };

  return (
    <Card className="p-5">
      <h2 className="text-[15px] font-semibold">Demo accounts</h2>
      <p className="mt-1 text-[13px] leading-relaxed text-fg-2">
        Pre-configured accounts for each role. Every session is signed in by the server and labelled as a demo session.
      </p>
      <div className="mt-4 space-y-2">
        {status.data && !status.data.enabled ? (
          <Alert tone="warn" title="Demo access is turned off">{status.data.message}</Alert>
        ) : (
          OPTIONS.map((o) => {
            const missing = status.data && status.data.roles[o.role] === false;
            return (
              <button key={o.role} type="button" onClick={() => enter(o.role)} disabled={Boolean(busy) || missing || status.isLoading}
                className="flex w-full items-center gap-3 rounded-control border border-border/70 bg-surface/60 px-3.5 py-2.5 text-left transition-colors hover:border-accent/60 disabled:opacity-50 disabled:hover:border-border/70">
                <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-md bg-accent/10 text-accent">{o.icon}</span>
                <span className="min-w-0 flex-1">
                  <span className="block text-sm font-medium text-fg">Enter as {o.label}</span>
                  <span className="block truncate text-[12px] text-muted">{missing ? "Not set up on this server" : o.text}</span>
                </span>
                {busy === o.role && <span className="h-4 w-4 animate-spin rounded-full border-2 border-accent border-t-transparent" aria-label="Signing in" />}
              </button>
            );
          })
        )}
        {status.data?.enabled && status.data.message && <Alert tone="warn">{status.data.message}</Alert>}
        {status.isError && <Alert tone="danger">{errorMessage(status.error, "Could not check demo availability.")}</Alert>}
        {error && <Alert tone="danger">{error}</Alert>}
      </div>
    </Card>
  );
}
