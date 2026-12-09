import { useQuery } from "@tanstack/react-query";
import { Activity, ClipboardCheck, Cpu, Database, HardDrive, Server } from "lucide-react";
import { Link } from "react-router-dom";
import { ActivityList } from "@/components/ActivityList";
import { Alert, Badge, Button, Card, CardBody, CardHeader, PageHeader, ProgressBar, Spinner, Stat, StatusBadge, TableWrap, Td, Th } from "@/components/ui";
import { errorMessage, formatBytes, formatNumber } from "@/lib/utils";
import { api } from "@/services/api";

export default function PlatformDashboard() {
  const status = useQuery({ queryKey: ["platform-status"], queryFn: api.platformStatus, refetchInterval: 15_000 });
  const overview = useQuery({ queryKey: ["platform-overview"], queryFn: api.platformOverview, refetchInterval: 30_000 });
  if (status.isLoading) return <Spinner />;
  if (status.isError) return <Alert tone="danger">{errorMessage(status.error)}</Alert>;
  const s = status.data!;
  const inst = s.counts.institutions;
  const pending = s.counts.pending_applications;

  return (
    <>
      <PageHeader title="Platform dashboard" description="Every college's status and the services they depend on, without signing in to each college."
        actions={<Link to="/platform/colleges?tab=pending"><Button variant={pending ? "primary" : "secondary"}><ClipboardCheck className="h-4 w-4" />Applications{pending ? ` (${pending})` : ""}</Button></Link>} />
      {pending > 0 && (
        <Alert tone="warn" title={`${pending} college application${pending === 1 ? "" : "s"} waiting for review`} className="mb-5">
          <Link to="/platform/colleges?tab=pending" className="text-accent hover:text-accent-hover">Review in College Management</Link>
        </Alert>
      )}
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <Stat label="Colleges" icon={<Activity className="h-4 w-4" />} value={formatNumber(inst.approved ?? 0)} sub={`${inst.suspended ?? 0} suspended, ${inst.rejected ?? 0} rejected`} />
        <Stat label="Database" icon={<Database className="h-4 w-4" />} tone={s.database.ok ? "success" : "danger"} value={<span className="text-xl">{s.database.ok ? "Connected" : "Down"}</span>} sub={s.database.info} />
        <Stat label="Ollama" icon={<Server className="h-4 w-4" />} tone={s.ollama.reachable ? "success" : "danger"} value={<span className="text-xl">{s.ollama.reachable ? "Running" : "Not reachable"}</span>} sub={s.ollama.version ? `Version ${s.ollama.version}` : s.ollama.error} />
        <Stat label="Vector store" icon={<HardDrive className="h-4 w-4" />} tone={s.vector_store.ok ? "success" : "danger"} value={<span className="text-xl">{s.vector_store.ok ? `${s.vector_store.collections} collections` : "Error"}</span>} sub="ChromaDB, one per college" />
      </div>

      <Card className="mt-5">
        <CardHeader title="Dataset and model status across colleges" description="Published dataset, retrieval index and LoRA adapter of each college." />
        <CardBody className="px-0 pb-2 pt-3">
          {overview.isLoading ? <Spinner /> : overview.isError ? <div className="px-5"><Alert tone="danger">{errorMessage(overview.error)}</Alert></div> : (
            <TableWrap>
              <thead><tr><Th>College</Th><Th>Status</Th><Th>Published dataset</Th><Th>Latest upload</Th><Th>Retrieval index</Th><Th>LoRA adapter</Th></tr></thead>
              <tbody>
                {overview.data!.colleges.map((c) => (
                  <tr key={c.institution.id}>
                    <Td className="font-medium text-fg">{c.institution.name}{c.institution.is_demo && <Badge className="ml-2" tone="info">demo</Badge>}</Td>
                    <Td><StatusBadge status={c.institution.status} /></Td>
                    <Td>{c.dataset.published_version_number ? `v${c.dataset.published_version_number} - ${formatNumber(c.dataset.course_count)} courses` : <span className="text-muted">none</span>}</Td>
                    <Td>{c.dataset.latest_version_number ? <span className="flex items-center gap-2">v{c.dataset.latest_version_number}<StatusBadge status={c.dataset.latest_status} /></span> : <span className="text-muted">-</span>}</Td>
                    <Td><StatusBadge status={c.index.status} />{c.index.vectors > 0 && <span className="num ml-2 text-[12px] text-muted">{formatNumber(c.index.vectors)}</span>}</Td>
                    <Td>{c.adapter.version_number ? <span className="flex items-center gap-2">v{c.adapter.version_number}<StatusBadge status={c.adapter.freshness ?? "unknown"} /></span>
                      : c.adapter.training ? <StatusBadge status="training" /> : <span className="text-muted">none</span>}</Td>
                  </tr>
                ))}
                {overview.data!.colleges.length === 0 && <tr><Td colSpan={6} className="text-center text-muted">No colleges yet.</Td></tr>}
              </tbody>
            </TableWrap>
          )}
        </CardBody>
      </Card>

      <div className="mt-5 grid gap-5 lg:grid-cols-2">
        <Card>
          <CardHeader title="Models" />
          <CardBody className="space-y-3 pt-3 text-sm">
            {[[s.ollama.base_model, s.ollama.base_model_installed], [s.ollama.embedding_model, s.ollama.embedding_model_installed]].map(([name, ok]) => (
              <div key={String(name)} className="flex justify-between"><span className="font-mono text-[13px] text-fg">{String(name)}</span><StatusBadge status={ok ? "ready" : "error"} label={ok ? "Installed" : "Missing"} /></div>
            ))}
            <div className="border-t border-border/50 pt-3">
              <p className="mb-2 text-[12px] font-medium uppercase tracking-wider text-muted">Loaded in memory</p>
              {s.ollama.loaded.length === 0 ? <p className="text-fg-2">None</p> : s.ollama.loaded.map((m) => (
                <div key={m.name} className="flex justify-between gap-3 py-0.5"><span className="truncate font-mono text-[12.5px]">{m.name}</span>
                  <span className="num shrink-0 text-[12.5px] text-fg-2">{formatBytes(m.size_bytes)} - {m.gpu_fraction != null ? `${Math.round(m.gpu_fraction * 100)}% GPU` : "?"}</span></div>
              ))}
            </div>
          </CardBody>
        </Card>
        <Card>
          <CardHeader title="Machine" />
          <CardBody className="space-y-4 pt-3 text-sm">
            <div><div className="flex justify-between"><span className="flex items-center gap-2 text-muted"><Cpu className="h-4 w-4" />CPU ({s.system.cpu_count} threads)</span><span className="num">{s.system.cpu_percent.toFixed(0)}%</span></div>
              <ProgressBar value={s.system.cpu_percent / 100} className="mt-1.5" tone={s.system.cpu_percent > 85 ? "warn" : "success"} /></div>
            <div><div className="flex justify-between"><span className="text-muted">Memory ({s.system.ram_total_gb} GB)</span><span className="num">{s.system.ram_used_percent.toFixed(0)}%</span></div>
              <ProgressBar value={s.system.ram_used_percent / 100} className="mt-1.5" tone={s.system.ram_used_percent > 85 ? "warn" : "success"} /></div>
            <div className="grid grid-cols-3 gap-3 border-t border-border/50 pt-3 text-center">
              {[["Users", s.counts.users], ["Course records", s.counts.courses], ["Chat messages", s.counts.chat_messages]].map(([l, v]) => (
                <div key={String(l)}><p className="num text-lg font-semibold">{formatNumber(v as number)}</p><p className="text-[12px] text-muted">{l}</p></div>
              ))}
            </div>
          </CardBody>
        </Card>
      </div>
      <Card className="mt-5">
        <CardHeader title="Recent activity" action={<Link to="/platform/activity" className="text-[13px] text-accent hover:text-accent-hover">Full log</Link>} />
        <CardBody className="pt-3"><ActivityList entries={s.recent_activity} /></CardBody>
      </Card>
    </>
  );
}
