import { useQuery } from "@tanstack/react-query";
import { FlaskConical } from "lucide-react";
import { AuthLayout } from "@/components/auth";
import { QuickDemoAccess } from "@/components/QuickDemoAccess";
import { Alert, Spinner } from "@/components/ui";
import { api } from "@/services/api";

/** Internal demonstration mode. Not linked from the public interface; only works when the server enables it. */
export default function DemoMode() {
  const status = useQuery({ queryKey: ["demo-status"], queryFn: api.demoStatus, retry: false });
  return (
    <AuthLayout title="Demonstration mode" subtitle="Internal access for project reviews and demonstrations. Demo sessions use a demonstration college with public catalog data and can change nothing outside it.">
      {status.isLoading ? <Spinner /> : status.data?.enabled ? <QuickDemoAccess /> : (
        <Alert tone="info" title="Demonstration mode is not available on this server">
          <span className="flex items-start gap-2"><FlaskConical className="mt-0.5 h-4 w-4 shrink-0" />It is turned on only in configured development environments (DEMO_ACCESS_ENABLED=true and python scripts/manage.py setup-demo).</span>
        </Alert>
      )}
    </AuthLayout>
  );
}
