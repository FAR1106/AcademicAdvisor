import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Cpu, Layers } from "lucide-react";
import { useEffect, useState } from "react";
import { ArchitectureCards } from "@/components/ArchitectureCards";
import { Alert, Button, Card, CardBody, CardHeader, EmptyState, Field, Input, Modal, PageHeader, Select, Spinner, StatusBadge, TableWrap, Td, Th } from "@/components/ui";
import { errorMessage, formatBytes, formatDate, formatNumber } from "@/lib/utils";
import { api } from "@/services/api";
import type { ArchitectureKey } from "@/types";

export default function Models() {
  const queryClient = useQueryClient();
  const status = useQuery({ queryKey: ["model-status"], queryFn: api.modelStatus, refetchInterval: 15_000 });
  const adapters = useQuery({
    queryKey: ["adapters"], queryFn: api.adapters,
    refetchInterval: (q) => (q.state.data?.some((a) => ["queued", "training", "merging"].includes(a.status)) ? 5000 : false),
  });
  const [cfg, setCfg] = useState({ default_architecture: "rag" as ArchitectureKey, temperature: 0.6, max_generation_tokens: 1536, context_length: 4096, retrieval_top_k: 4 });
  const [cfgMsg, setCfgMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [trainOpen, setTrainOpen] = useState(false);
  const [train, setTrain] = useState({ max_courses: 200, epochs: 3 });

  useEffect(() => {
    if (status.data) {
      const c = status.data.configuration;
      setCfg({ default_architecture: c.default_architecture, temperature: c.temperature, max_generation_tokens: c.max_generation_tokens, context_length: c.context_length, retrieval_top_k: c.retrieval_top_k });
    }
  }, [status.data]);

  const saveCfg = useMutation({
    mutationFn: () => api.updateModelConfig(cfg),
    onSuccess: () => { setCfgMsg({ ok: true, text: "Configuration saved. It applies to the next question." }); void queryClient.invalidateQueries({ queryKey: ["model-status"] }); },
    onError: (e) => setCfgMsg({ ok: false, text: errorMessage(e) }),
  });
  const startTrain = useMutation({
    mutationFn: () => api.trainAdapter(train),
    onSuccess: () => { setTrainOpen(false); void queryClient.invalidateQueries({ queryKey: ["adapters"] }); },
  });
  const activate = useMutation({ mutationFn: (id: number) => api.activateAdapter(id), onSuccess: () => void queryClient.invalidateQueries() });

  if (status.isLoading) return <Spinner />;
  if (status.isError) return <Alert tone="danger">{errorMessage(status.error)}</Alert>;
  const s = status.data!;

  return (
    <>
      <PageHeader title="Models" description="Availability of the four architectures, generation settings, and LoRA adapters for your college." />
      <ArchitectureCards architectures={s.architectures} value={cfg.default_architecture} onChange={() => undefined} allowUnavailable disabled />

      <div className="mt-5 grid gap-5 lg:grid-cols-2">
        <Card>
          <CardHeader title="Runtime" description="Ollama service and the models currently loaded in memory." />
          <CardBody className="space-y-3 pt-3 text-sm">
            <div className="flex justify-between"><span className="text-muted">Ollama</span><StatusBadge status={s.ollama.reachable ? "ready" : "error"} label={s.ollama.reachable ? `Running ${s.ollama.version ?? ""}` : "Not reachable"} /></div>
            <div className="flex justify-between"><span className="text-muted">Base model</span><span className="font-mono text-[13px] text-fg">{s.configuration.base_model}</span></div>
            <div className="flex justify-between"><span className="text-muted">Embedding model</span><span className="font-mono text-[13px] text-fg">{s.configuration.embedding_model}</span></div>
            <div className="flex justify-between"><span className="text-muted">Retrieval index</span>
              <span className="flex items-center gap-2"><span className="num text-fg-2">{formatNumber(s.index.vectors)} / {formatNumber(s.index.expected)}</span><StatusBadge status={s.index.status} /></span></div>
            <div className="border-t border-border/50 pt-3">
              <p className="mb-2 text-[12px] font-medium uppercase tracking-wider text-muted">Loaded now</p>
              {s.ollama.loaded.length === 0 ? <p className="text-fg-2">No model is loaded. The first question will include model loading time.</p> : (
                <ul className="space-y-1.5">{s.ollama.loaded.map((m) => (
                  <li key={m.name} className="flex justify-between gap-3"><span className="truncate font-mono text-[12.5px] text-fg">{m.name}</span>
                    <span className="num shrink-0 text-[12.5px] text-fg-2">{formatBytes(m.size_bytes)} - {m.gpu_fraction != null ? `${Math.round(m.gpu_fraction * 100)}% GPU` : "?"} - ctx {m.context_length ?? "?"}</span></li>
                ))}</ul>
              )}
            </div>
          </CardBody>
        </Card>

        <Card>
          <CardHeader title="Generation settings" description="Applied to every architecture, so comparisons stay fair." />
          <CardBody className="space-y-3.5 pt-3">
            {cfgMsg && <Alert tone={cfgMsg.ok ? "success" : "danger"}>{cfgMsg.text}</Alert>}
            <Field label="Default architecture for students">
              {(id) => <Select id={id} value={cfg.default_architecture} onChange={(e) => setCfg({ ...cfg, default_architecture: e.target.value as ArchitectureKey })}>
                {s.architectures.map((a) => <option key={a.key} value={a.key}>{a.label}</option>)}</Select>}
            </Field>
            <div className="grid gap-3.5 sm:grid-cols-2">
              <Field label="Temperature" hint="0.6 is the tested value for this model.">{(id) => <Input id={id} type="number" step="0.05" min={0} max={1.5} value={cfg.temperature} onChange={(e) => setCfg({ ...cfg, temperature: Number(e.target.value) })} />}</Field>
              <Field label="Retrieval top-k">{(id) => <Input id={id} type="number" min={1} max={12} value={cfg.retrieval_top_k} onChange={(e) => setCfg({ ...cfg, retrieval_top_k: Number(e.target.value) })} />}</Field>
              <Field label="Max generated tokens" hint="Includes the model's reasoning.">{(id) => <Input id={id} type="number" min={128} max={4096} step={64} value={cfg.max_generation_tokens} onChange={(e) => setCfg({ ...cfg, max_generation_tokens: Number(e.target.value) })} />}</Field>
              <Field label="Context length">{(id) => <Input id={id} type="number" min={1024} max={16384} step={512} value={cfg.context_length} onChange={(e) => setCfg({ ...cfg, context_length: Number(e.target.value) })} />}</Field>
            </div>
            <div className="flex justify-end"><Button variant="secondary" loading={saveCfg.isPending} onClick={() => { setCfgMsg(null); saveCfg.mutate(); }}>Save settings</Button></div>
          </CardBody>
        </Card>
      </div>

      <Card className="mt-5">
        <CardHeader title="LoRA adapters" description={`Fine-tuned on ${s.configuration.hf_base_model}; base weights stay frozen. An adapter is marked outdated when a different dataset version is published.`}
          action={<Button size="sm" onClick={() => { startTrain.reset(); setTrainOpen(true); }} disabled={!s.dataset.published_version_id}><Layers className="h-4 w-4" />Train adapter</Button>} />
        <CardBody className="px-0 pb-2 pt-3">
          {activate.isError && <div className="px-5 pb-3"><Alert tone="danger">{errorMessage(activate.error)}</Alert></div>}
          {adapters.isLoading ? <Spinner /> : !adapters.data?.length ? (
            <EmptyState icon={<Cpu className="h-5 w-5" />} title="No adapters yet" description="PEFT-LoRA and Hybrid need a trained adapter. Training runs on this machine and can take from minutes (GPU) to hours (CPU)." />
          ) : (
            <TableWrap>
              <thead><tr><Th>Version</Th><Th>Status</Th><Th>Trained on</Th><Th>Freshness</Th><Th>Validation loss</Th><Th>Device</Th><Th>Finished</Th><Th className="text-right">Action</Th></tr></thead>
              <tbody>
                {adapters.data.map((a) => {
                  const m = a.metrics as { initial_validation_loss?: number; final_validation_loss?: number; step?: number; total_steps?: number };
                  return (
                    <tr key={a.id}>
                      <Td className="font-semibold text-fg">v{a.version_number}{a.is_active && <span className="ml-2 text-[12px] font-normal text-accent">active</span>}</Td>
                      <Td><StatusBadge status={a.status} />
                        {a.status === "training" && m.total_steps && <p className="num mt-1 text-[12px] text-muted">step {m.step ?? 0} / {m.total_steps}</p>}
                        {a.error && <p className="mt-1 max-w-[240px] text-[12px] text-danger">{a.error}</p>}</Td>
                      <Td>{a.trained_dataset_version_number ? `dataset v${a.trained_dataset_version_number}` : "-"}</Td>
                      <Td><StatusBadge status={a.freshness} /></Td>
                      <Td className="num">{m.initial_validation_loss != null ? `${m.initial_validation_loss.toFixed(3)} -> ${m.final_validation_loss?.toFixed(3) ?? "..."}` : "-"}</Td>
                      <Td className="font-mono text-[12.5px]">{String(a.config.device ?? "-")} {String(a.config.dtype ?? "")}</Td>
                      <Td className="whitespace-nowrap">{formatDate(a.completed_at)}</Td>
                      <Td className="text-right">{a.status === "ready" && !a.is_active && <Button size="sm" variant="outline" loading={activate.isPending} onClick={() => activate.mutate(a.id)}>Activate</Button>}</Td>
                    </tr>
                  );
                })}
              </tbody>
            </TableWrap>
          )}
        </CardBody>
      </Card>

      <Modal open={trainOpen} onClose={() => setTrainOpen(false)} title="Train a LoRA adapter"
        footer={<><Button variant="secondary" onClick={() => setTrainOpen(false)}>Cancel</Button><Button loading={startTrain.isPending} onClick={() => startTrain.mutate()}>Start training</Button></>}>
        <div className="space-y-4 text-sm text-fg-2">
          <p>Trains on dataset version {s.dataset.published_version_number}. Questions are generated from the stored records; benchmark wordings are excluded. When training finishes the adapter is merged into the base model and registered with Ollama.</p>
          <div className="grid gap-3 sm:grid-cols-2">
            <Field label="Courses to train on" hint="More courses take longer.">{(id) => <Input id={id} type="number" min={20} max={5000} value={train.max_courses} onChange={(e) => setTrain({ ...train, max_courses: Number(e.target.value) })} />}</Field>
            <Field label="Epochs">{(id) => <Input id={id} type="number" min={1} max={10} step={1} value={train.epochs} onChange={(e) => setTrain({ ...train, epochs: Number(e.target.value) })} />}</Field>
          </div>
          {startTrain.isError && <Alert tone="danger">{errorMessage(startTrain.error)}</Alert>}
        </div>
      </Modal>
    </>
  );
}
