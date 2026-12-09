import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { FlaskConical, Play } from "lucide-react";
import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { ArchitectureCards, ARCH_LABELS } from "@/components/ArchitectureCards";
import { ArchitectureComparison } from "@/components/ArchitectureComparison";
import { LossChart } from "@/components/charts";
import { Alert, Button, Card, CardBody, CardHeader, EmptyState, Field, PageHeader, ProgressBar, Select, Spinner, StatusBadge, TableWrap, Td, Th } from "@/components/ui";
import { errorMessage, formatDate, formatNumber } from "@/lib/utils";
import { api } from "@/services/api";
import type { ArchitectureKey } from "@/types";

export default function Evaluation() {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const status = useQuery({ queryKey: ["model-status"], queryFn: api.modelStatus });
  const runs = useQuery({ queryKey: ["eval-runs"], queryFn: api.runs, refetchInterval: (q) => (q.state.data?.some((r) => r.status === "running" || r.status === "pending") ? 5000 : false) });
  const training = useQuery({ queryKey: ["training-history"], queryFn: api.trainingHistory });
  const resources = useQuery({ queryKey: ["resources"], queryFn: api.resources, refetchInterval: 10_000 });
  const [selected, setSelected] = useState<ArchitectureKey[]>(["prompt_only", "rag", "lora", "hybrid"]);
  const [perCategory, setPerCategory] = useState(3);
  const start = useMutation({
    mutationFn: () => api.startRun({ architectures: selected, per_category: perCategory }),
    onSuccess: (run) => { void queryClient.invalidateQueries({ queryKey: ["eval-runs"] }); navigate(`/admin/evaluation/runs/${run.id}`); },
  });

  const latest = runs.data?.find((r) => r.status === "completed" && r.summary);
  const toggle = (k: ArchitectureKey) => setSelected((s) => (s.includes(k) ? s.filter((x) => x !== k) : [...s, k]));
  const adapter = training.data?.find((t) => t.is_active) ?? training.data?.[0];

  return (
    <>
      <PageHeader title="Evaluation" description="Run the same benchmark through each architecture and compare correctness, hallucination, retrieval quality, latency and cost. Only recorded results are shown." />

      <Card>
        <CardHeader title="New benchmark run" description="Questions and gold answers are generated from your published dataset. Each question goes through every selected architecture with identical settings." />
        <CardBody className="space-y-4">
          {status.isLoading ? <Spinner /> : status.data && (
            <ArchitectureCards architectures={status.data.architectures} value={selected} onChange={toggle} allowUnavailable />
          )}
          <div className="flex flex-wrap items-end gap-4">
            <Field label="Questions per category" className="w-56">
              {(id) => <Select id={id} value={perCategory} onChange={(e) => setPerCategory(Number(e.target.value))}>
                {[1, 2, 3, 5, 8].map((n) => <option key={n} value={n}>{n} ({n * 8} questions)</option>)}</Select>}
            </Field>
            <Button loading={start.isPending} disabled={!selected.length} onClick={() => start.mutate()}><Play className="h-4 w-4" />Run benchmark</Button>
            <p className="pb-2 text-[12.5px] text-muted">Unavailable architectures are recorded as PENDING. Expect roughly 20-60 s per answer on this hardware.</p>
          </div>
          {start.isError && <Alert tone="danger">{errorMessage(start.error)}</Alert>}
        </CardBody>
      </Card>

      <h2 className="mb-3 mt-8 text-lg font-semibold">Latest completed comparison</h2>
      {runs.isLoading ? <Spinner /> : !latest ? (
        <Card><EmptyState icon={<FlaskConical className="h-5 w-5" />} title="No completed benchmark yet" description="All metrics are PENDING until a benchmark has run." /></Card>
      ) : (
        <>
          <p className="mb-3 text-[13px] text-fg-2">Run #{latest.id} - {latest.question_count} questions - dataset v{latest.dataset_version_number ?? "?"} - adapter {latest.adapter_version_number ? `v${latest.adapter_version_number}` : "none"} - {formatDate(latest.completed_at)}{" "}
            <Link to={`/admin/evaluation/runs/${latest.id}`} className="text-accent hover:text-accent-hover">View answers</Link></p>
          <ArchitectureComparison summary={latest.summary!} />
        </>
      )}

      <div className="mt-8 grid gap-5 lg:grid-cols-[1.4fr_1fr]">
        <Card>
          <CardHeader title="LoRA training and validation loss" description={adapter ? `Adapter v${adapter.version_number} - ${formatNumber(adapter.train_examples)} training / ${formatNumber(adapter.validation_examples)} validation examples - ${adapter.device ?? "?"} ${adapter.dtype ?? ""}${adapter.training_seconds ? ` - ${(adapter.training_seconds / 60).toFixed(1)} min` : ""}` : undefined} />
          <CardBody className="pt-3">
            {!adapter || !adapter.history.length ? <p className="py-8 text-center text-sm text-muted">PENDING - no adapter has been trained.</p> : (
              <>
                <LossChart data={adapter.history} />
                <p className="mt-2 text-[12.5px] text-fg-2">Validation loss {adapter.initial_validation_loss?.toFixed(3)} before training, {adapter.final_validation_loss?.toFixed(3)} after. {formatNumber(adapter.trainable_parameters)} trainable parameters.</p>
              </>
            )}
          </CardBody>
        </Card>
        <Card>
          <CardHeader title="Machine right now" />
          <CardBody className="space-y-3 pt-3 text-sm">
            {resources.data ? (
              <>
                <div><div className="flex justify-between"><span className="text-muted">CPU ({resources.data.cpu_threads} threads)</span><span className="num">{resources.data.cpu_percent.toFixed(0)}%</span></div><ProgressBar value={resources.data.cpu_percent / 100} className="mt-1.5" /></div>
                <div><div className="flex justify-between"><span className="text-muted">RAM</span><span className="num">{resources.data.ram_used_gb} / {resources.data.ram_total_gb} GB</span></div><ProgressBar value={resources.data.ram_percent / 100} className="mt-1.5" /></div>
                <p className="text-[12.5px] text-muted">GPU utilisation is sampled during benchmark runs and shown per architecture in the cost table.</p>
              </>
            ) : <Spinner />}
          </CardBody>
        </Card>
      </div>

      <Card className="mt-5">
        <CardHeader title="Experiment history" />
        <CardBody className="px-0 pb-2 pt-3">
          {!runs.data?.length ? <p className="px-5 pb-4 text-sm text-muted">No runs yet.</p> : (
            <TableWrap>
              <thead><tr><Th>Run</Th><Th>Started</Th><Th>Architectures</Th><Th>Questions</Th><Th>Progress</Th><Th>Status</Th></tr></thead>
              <tbody>{runs.data.map((r) => (
                <tr key={r.id} className="hover:bg-elevated/20">
                  <Td><Link to={`/admin/evaluation/runs/${r.id}`} className="font-medium text-fg hover:text-accent">#{r.id}</Link></Td>
                  <Td className="whitespace-nowrap">{formatDate(r.created_at)}</Td>
                  <Td className="text-[12.5px]">{r.architectures.map((a) => ARCH_LABELS[a]).join(", ")}</Td>
                  <Td className="num">{r.question_count}</Td>
                  <Td className="min-w-[140px]"><ProgressBar value={r.total_items ? r.completed_items / r.total_items : 0} tone={r.status === "running" ? "warn" : "success"} /><p className="num mt-1 text-[12px] text-muted">{r.completed_items} / {r.total_items}</p></Td>
                  <Td><StatusBadge status={r.status} />{r.error && <p className="mt-1 max-w-[220px] text-[12px] text-danger">{r.error}</p>}</Td>
                </tr>
              ))}</tbody>
            </TableWrap>
          )}
        </CardBody>
      </Card>
    </>
  );
}
