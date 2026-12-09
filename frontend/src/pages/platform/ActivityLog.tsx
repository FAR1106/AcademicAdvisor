import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { ActivityList } from "@/components/ActivityList";
import { Alert, Card, CardBody, PageHeader, Select, Spinner } from "@/components/ui";
import { errorMessage } from "@/lib/utils";
import { api } from "@/services/api";

const FILTERS = [
  { value: "", label: "All activity" },
  { value: "auth.", label: "Sign-ins and passwords" },
  { value: "college.", label: "College applications" },
  { value: "institution.", label: "College changes" },
  { value: "dataset.", label: "Datasets" },
  { value: "student.", label: "Students" },
  { value: "adapter.", label: "Adapters" },
  { value: "demo.", label: "Demo environment" },
];

export default function ActivityLog() {
  const [action, setAction] = useState("");
  const log = useQuery({ queryKey: ["platform-audit", action], queryFn: () => api.platformAudit({ action: action || undefined, limit: 300 }) });
  return (
    <>
      <PageHeader title="Activity log" description="Audit trail across the platform, newest first."
        actions={<Select aria-label="Filter activity" value={action} onChange={(e) => setAction(e.target.value)} className="w-auto min-w-[220px]">
          {FILTERS.map((f) => <option key={f.value} value={f.value}>{f.label}</option>)}
        </Select>} />
      <Card>
        <CardBody>
          {log.isLoading ? <Spinner /> : log.isError ? <Alert tone="danger">{errorMessage(log.error)}</Alert>
            : <ActivityList entries={log.data!.map((e) => ({ ...e, user: [e.user, e.institution].filter(Boolean).join(" - ") || null }))} />}
        </CardBody>
      </Card>
    </>
  );
}
