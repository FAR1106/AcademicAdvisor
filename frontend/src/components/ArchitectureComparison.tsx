import { ARCH_LABELS } from "@/components/ArchitectureCards";
import { CHART, MetricBars, StackedLatency } from "@/components/charts";
import { Badge, Card, CardBody, CardHeader, TableWrap, Td, Th } from "@/components/ui";
import { formatNumber, formatPercent, formatSeconds } from "@/lib/utils";
import type { ArchitectureKey, ArchSummary } from "@/types";

const ORDER: ArchitectureKey[] = ["prompt_only", "rag", "lora", "hybrid"];

/** Charts and tables for one run's per-architecture summary. Values that were not measured are marked, never filled in. */
export function ArchitectureComparison({ summary }: { summary: Record<string, ArchSummary> }) {
  const archs = ORDER.filter((a) => summary[a]);
  const series = (pick: (s: ArchSummary) => number | null | undefined) =>
    archs.map((a) => ({ name: ARCH_LABELS[a], value: summary[a].status === "COMPLETED" ? (pick(summary[a]) ?? null) : null, pending: summary[a].status !== "COMPLETED" }));
  const sec = (v: number) => `${(v / 1000).toFixed(1)}s`;
  const pct = (v: number) => `${Math.round(v * 100)}%`;
  const done = archs.filter((a) => summary[a].status === "COMPLETED");
  const stages = done.map((a) => {
    const l = summary[a].latency ?? {};
    const s = (k: string) => ((l[k] as number | null) ?? 0) / 1000;
    return { name: ARCH_LABELS[a], retrieval: s("mean_embedding_ms") + s("mean_retrieval_ms") + s("mean_database_ms"), prompt: s("mean_prompt_eval_ms"),
      thinking: s("mean_thinking_ms"), answer: Math.max(0, s("mean_total_ms") - s("mean_thinking_ms") - s("mean_prompt_eval_ms") - (s("mean_embedding_ms") + s("mean_retrieval_ms") + s("mean_database_ms"))) };
  });

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap gap-2">
        {archs.map((a) => <Badge key={a} tone={summary[a].status === "COMPLETED" ? "success" : "warn"} dot>{ARCH_LABELS[a]}: {summary[a].status}{summary[a].reason ? ` (${summary[a].reason})` : ""}</Badge>)}
      </div>
      <div className="grid gap-5 md:grid-cols-2 xl:grid-cols-3">
        <Card><CardHeader title="Answer correctness" description="Automated score, 0 to 1" /><CardBody><MetricBars data={series((s) => s.automated?.correctness)} format={pct} domain={[0, 1]} /></CardBody></Card>
        <Card><CardHeader title="Hallucination rate" description="Automated; lower is better" /><CardBody><MetricBars data={series((s) => s.automated?.hallucination_rate)} color={CHART.red} format={pct} domain={[0, 1]} /></CardBody></Card>
        <Card><CardHeader title="Answer relevance" description="Embedding similarity of question and answer" /><CardBody><MetricBars data={series((s) => s.automated?.relevance)} color={CHART.grey} domain={[0, 1]} /></CardBody></Card>
        <Card><CardHeader title="Context faithfulness" description="Course codes in the answer found in retrieved records" /><CardBody><MetricBars data={series((s) => s.automated?.context_faithfulness)} color={CHART.emerald} format={pct} domain={[0, 1]} /></CardBody></Card>
        <Card><CardHeader title="Retrieval precision / recall" description="Retrieved records vs. records that answer the question" /><CardBody className="space-y-2">
          <MetricBars data={series((s) => s.automated?.retrieval_precision)} color={CHART.grey} format={pct} domain={[0, 1]} />
          <MetricBars data={series((s) => s.automated?.retrieval_recall)} color={CHART.green} format={pct} domain={[0, 1]} />
        </CardBody></Card>
        <Card><CardHeader title="Time to first answer token" description="Mean; includes the model's hidden reasoning" /><CardBody><MetricBars data={series((s) => s.latency?.mean_ttft_ms)} color={CHART.emerald} format={sec} /></CardBody></Card>
      </div>

      {stages.length > 0 && (
        <Card>
          <CardHeader title="Where the time goes" description="Mean seconds per stage of a warm request" />
          <CardBody><StackedLatency data={stages} keys={[{ key: "retrieval", label: "Retrieval", color: CHART.steel }, { key: "prompt", label: "Prompt evaluation", color: CHART.amber },
            { key: "thinking", label: "Reasoning (hidden)", color: CHART.grey }, { key: "answer", label: "Answer generation", color: CHART.green }]} /></CardBody>
        </Card>
      )}

      <Card>
        <CardHeader title="Summary table" description="Automated metrics and human-reviewed scores are separate columns. Dashes mean not measured or not applicable." />
        <CardBody className="px-0 pb-2">
          <TableWrap>
            <thead><tr><Th>Architecture</Th><Th>Answered</Th><Th>Correct (auto)</Th><Th>Halluc. (auto)</Th><Th>Correct (human)</Th><Th>Halluc. (human)</Th><Th>Mean latency</Th><Th>p95 latency</Th><Th>TTFT</Th><Th>Tokens / answer</Th><Th>Tok/s</Th><Th>CPU</Th><Th>GPU</Th></tr></thead>
            <tbody>
              {archs.map((a) => {
                const s = summary[a];
                if (s.status !== "COMPLETED") return <tr key={a}><Td className="font-medium text-fg">{ARCH_LABELS[a]}</Td><Td colSpan={12} className="text-warn">PENDING{s.reason ? ` - ${s.reason}` : ""}</Td></tr>;
                const l = s.latency ?? {}, c = s.cost ?? {}, h = s.human!;
                return (
                  <tr key={a}>
                    <Td className="font-medium text-fg">{ARCH_LABELS[a]}</Td>
                    <Td className="num">{s.answered}/{s.questions}{s.errors ? <span className="text-danger"> ({s.errors} err)</span> : null}</Td>
                    <Td className="num text-fg">{formatPercent(s.automated?.correctness)}</Td>
                    <Td className="num">{formatPercent(s.automated?.hallucination_rate)}</Td>
                    <Td className="num">{h.reviewed ? `${formatPercent(h.correctness)} (n=${h.reviewed})` : "-"}</Td>
                    <Td className="num">{h.reviewed ? formatPercent(h.hallucination_rate) : "-"}</Td>
                    <Td className="num">{formatSeconds(l.mean_total_ms as number)}</Td>
                    <Td className="num">{formatSeconds(l.p95_total_ms as number)}</Td>
                    <Td className="num">{formatSeconds(l.mean_ttft_ms as number)}</Td>
                    <Td className="num">{formatNumber(c.mean_output_tokens as number)}</Td>
                    <Td className="num">{formatNumber(c.mean_tokens_per_second as number, 1)}</Td>
                    <Td className="num">{c.mean_cpu_percent != null ? `${formatNumber(c.mean_cpu_percent as number)}%` : "-"}</Td>
                    <Td className="num">{c.mean_gpu_percent != null ? `${formatNumber(c.mean_gpu_percent as number)}%` : "not measured"}</Td>
                  </tr>
                );
              })}
            </tbody>
          </TableWrap>
        </CardBody>
      </Card>
    </div>
  );
}
