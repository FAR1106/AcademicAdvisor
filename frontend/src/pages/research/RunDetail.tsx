import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft } from "lucide-react";
import { useMemo, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { ArchitectureComparison } from "@/components/ArchitectureComparison";
import { ARCH_LABELS } from "@/components/ArchitectureCards";
import { Alert, Badge, Button, Card, CardBody, PageHeader, ProgressBar, Select, Spinner, StatusBadge, Tabs, Textarea } from "@/components/ui";
import { errorMessage, formatSeconds } from "@/lib/utils";
import { api } from "@/services/api";
import type { EvalResult } from "@/types";

function ReviewForm({ result }: { result: EvalResult }) {
  const queryClient = useQueryClient();
  const [correctness, setCorrectness] = useState(result.human_correctness == null ? "" : String(result.human_correctness));
  const [halluc, setHalluc] = useState(result.human_hallucination == null ? "" : result.human_hallucination ? "yes" : "no");
  const [notes, setNotes] = useState(result.human_notes ?? "");
  const save = useMutation({
    mutationFn: () => api.reviewResult(result.id, { correctness: correctness === "" ? null : Number(correctness), hallucination: halluc === "" ? null : halluc === "yes", notes: notes.trim() || null }),
    onSuccess: () => void queryClient.invalidateQueries({ queryKey: ["eval-run"] }),
  });
  return (
    <div className="mt-3 grid gap-2 border-t border-border/50 pt-3 sm:grid-cols-[150px_150px_1fr_auto] sm:items-start">
      <Select aria-label="Human correctness" value={correctness} onChange={(e) => setCorrectness(e.target.value)} className="h-9">
        <option value="">Correctness: -</option><option value="1">Correct</option><option value="0.5">Partly correct</option><option value="0">Incorrect</option>
      </Select>
      <Select aria-label="Human hallucination" value={halluc} onChange={(e) => setHalluc(e.target.value)} className="h-9">
        <option value="">Hallucination: -</option><option value="no">No hallucination</option><option value="yes">Hallucinated</option>
      </Select>
      <Textarea aria-label="Review notes" rows={1} value={notes} onChange={(e) => setNotes(e.target.value)} placeholder="Notes" className="min-h-9 py-1.5" />
      <Button size="sm" variant="secondary" loading={save.isPending} onClick={() => save.mutate()}>{save.isSuccess ? "Saved" : "Save review"}</Button>
    </div>
  );
}

export default function RunDetail() {
  const { runId } = useParams();
  const [tab, setTab] = useState<"summary" | "answers">("summary");
  const [arch, setArch] = useState("all");
  const [category, setCategory] = useState("all");
  const run = useQuery({ queryKey: ["eval-run", runId], queryFn: () => api.run(Number(runId)),
    refetchInterval: (q) => (q.state.data && ["running", "pending"].includes(q.state.data.status) ? 5000 : false) });
  const queryClient = useQueryClient();
  const cancel = useMutation({ mutationFn: () => api.cancelRun(Number(runId)), onSuccess: () => void queryClient.invalidateQueries({ queryKey: ["eval-run"] }) });

  const grouped = useMemo(() => {
    const rows = (run.data?.results ?? []).filter((r) => (arch === "all" || r.architecture === arch) && (category === "all" || r.category === category));
    const by: Record<string, EvalResult[]> = {};
    rows.forEach((r) => { (by[r.question_id] ??= []).push(r); });
    return by;
  }, [run.data, arch, category]);

  if (run.isLoading) return <Spinner />;
  if (run.isError) return <Alert tone="danger">{errorMessage(run.error)}</Alert>;
  const r = run.data!;
  const categories = Array.from(new Set(r.results.map((x) => x.category)));

  return (
    <>
      <Link to="/admin/evaluation" className="mb-3 inline-flex items-center gap-1.5 text-[13px] text-fg-2 hover:text-fg"><ArrowLeft className="h-3.5 w-3.5" />Evaluation</Link>
      <PageHeader title={`Benchmark run #${r.id}`}
        description={`${r.question_count} questions - dataset v${r.dataset_version_number ?? "?"} - adapter ${r.adapter_version_number ? `v${r.adapter_version_number}` : "none"}${r.results_file ? ` - raw results: ${r.results_file}` : ""}`}
        actions={<><StatusBadge status={r.status} />{["running", "pending"].includes(r.status) && <Button size="sm" variant="danger" loading={cancel.isPending} onClick={() => cancel.mutate()}>Cancel run</Button>}</>} />
      {["running", "pending"].includes(r.status) && (
        <Card className="mb-5 p-4"><div className="flex justify-between text-sm"><span className="text-fg-2">Running - results appear as each answer finishes</span><span className="num">{r.completed_items} / {r.total_items}</span></div>
          <ProgressBar value={r.total_items ? r.completed_items / r.total_items : 0} tone="warn" className="mt-2" /></Card>
      )}
      {r.error && r.status !== "cancelled" && <Alert tone="danger" className="mb-5">{r.error}</Alert>}
      <Tabs value={tab} onChange={setTab} items={[{ value: "summary", label: "Comparison" }, { value: "answers", label: "Answers and review", count: r.results.length }]} />
      <div className="mt-5">
        {tab === "summary" ? <ArchitectureComparison summary={r.summary} /> : (
          <>
            <div className="mb-4 flex flex-wrap gap-3">
              <Select aria-label="Architecture filter" value={arch} onChange={(e) => setArch(e.target.value)} className="w-auto">
                <option value="all">All architectures</option>{r.architectures.map((a) => <option key={a} value={a}>{ARCH_LABELS[a]}</option>)}
              </Select>
              <Select aria-label="Category filter" value={category} onChange={(e) => setCategory(e.target.value)} className="w-auto">
                <option value="all">All categories</option>{categories.map((c) => <option key={c} value={c}>{c.replace(/_/g, " ")}</option>)}
              </Select>
            </div>
            <div className="space-y-4">
              {Object.entries(grouped).map(([qid, rows]) => (
                <Card key={qid}>
                  <CardBody>
                    <div className="flex flex-wrap items-center gap-2"><Badge>{rows[0].category.replace(/_/g, " ")}</Badge><span className="text-[12px] text-muted">{qid}</span></div>
                    <p className="mt-2 font-medium text-fg">{rows[0].question}</p>
                    <p className="mt-1 text-[13px] text-fg-2"><span className="text-muted">Reference: </span>{rows[0].reference_answer}</p>
                    <div className="mt-4 space-y-4">
                      {rows.map((x) => (
                        <div key={x.id} className="rounded-control border border-border/60 bg-surface/50 p-3.5">
                          <div className="flex flex-wrap items-center gap-2 text-[12.5px]">
                            <span className="font-semibold text-fg">{ARCH_LABELS[x.architecture]}</span>
                            {x.error ? <Badge tone="danger">error</Badge> : <>
                              <Badge tone={(x.metrics.correctness ?? 0) >= 0.75 ? "success" : (x.metrics.correctness ?? 0) > 0 ? "warn" : "danger"}>auto correctness {(x.metrics.correctness ?? 0).toFixed(2)}</Badge>
                              {x.metrics.hallucination && <Badge tone="danger">auto: hallucination</Badge>}
                            </>}
                            <span className="num ml-auto text-muted">{formatSeconds(x.timings.total_ms)} total - TTFT {formatSeconds(x.timings.ttft_ms)}</span>
                          </div>
                          <p className="mt-2 whitespace-pre-wrap text-[14px] leading-relaxed text-fg/90">{x.error ?? x.generated_answer}</p>
                          {x.retrieved.length > 0 && <p className="mt-2 text-[12px] text-muted">Retrieved: {x.retrieved.map((s) => s.course_code).join(", ")}</p>}
                          {!x.error && <ReviewForm result={x} />}
                        </div>
                      ))}
                    </div>
                  </CardBody>
                </Card>
              ))}
              {Object.keys(grouped).length === 0 && <p className="text-sm text-muted">No answers recorded yet.</p>}
            </div>
          </>
        )}
      </div>
    </>
  );
}
