import { Check, GitMerge, Layers, MessageSquare, Search } from "lucide-react";
import type { ReactNode } from "react";
import { Badge } from "@/components/ui";
import { cn } from "@/lib/utils";
import type { Architecture, ArchitectureKey } from "@/types";

// eslint-disable-next-line react-refresh/only-export-components
export const ARCH_ICONS: Record<ArchitectureKey, ReactNode> = {
  prompt_only: <MessageSquare className="h-4 w-4" />,
  rag: <Search className="h-4 w-4" />,
  lora: <Layers className="h-4 w-4" />,
  hybrid: <GitMerge className="h-4 w-4" />,
};

// eslint-disable-next-line react-refresh/only-export-components
export const ARCH_LABELS: Record<ArchitectureKey, string> = { prompt_only: "Prompt-Only", rag: "RAG", lora: "PEFT-LoRA", hybrid: "Hybrid" };

function configLine(a: Architecture): string {
  const parts: string[] = [];
  if (a.uses_retrieval) parts.push(a.dataset_version_number ? `dataset v${a.dataset_version_number}, top-${a.retrieval_top_k}` : "no dataset");
  if (a.uses_adapter) parts.push(a.adapter_version_number ? `adapter v${a.adapter_version_number}` : "no adapter");
  if (!parts.length) parts.push("no catalog access");
  return parts.join(" - ");
}

interface Props {
  architectures: Architecture[];
  value: ArchitectureKey | ArchitectureKey[];
  onChange: (key: ArchitectureKey) => void;
  compact?: boolean;
  disabled?: boolean;
  allowUnavailable?: boolean;
}

/** The four architectures as selectable cards. Used for the chat selector and for benchmark selection. */
export function ArchitectureCards({ architectures, value, onChange, compact, disabled, allowUnavailable }: Props) {
  const selected = (key: ArchitectureKey) => (Array.isArray(value) ? value.includes(key) : value === key);
  const multi = Array.isArray(value);
  return (
    <div className={cn("grid gap-2.5", compact ? "grid-flow-col auto-cols-[minmax(150px,1fr)] overflow-x-auto pb-1 sm:grid-flow-row sm:grid-cols-4 sm:overflow-visible sm:pb-0" : "sm:grid-cols-2 xl:grid-cols-4")}
      role={multi ? "group" : "radiogroup"} aria-label="Model architecture">
      {architectures.map((a) => {
        const isSelected = selected(a.key);
        const blocked = disabled || (!a.available && !allowUnavailable);
        return (
          <button key={a.key} type="button" role={multi ? "checkbox" : "radio"} aria-checked={isSelected} disabled={blocked}
            onClick={() => onChange(a.key)} title={a.available ? a.description : a.unavailable_reason ?? undefined}
            className={cn(
              "group relative rounded-card border text-left transition-colors duration-150",
              compact ? "px-3 py-2.5" : "p-4",
              isSelected ? "border-accent/70 bg-accent/[0.07]" : "border-border/70 bg-card/60 hover:border-muted",
              blocked && "cursor-not-allowed opacity-55 hover:border-border/70")}>
            <div className="flex items-center gap-2">
              <span className={cn("flex h-6 w-6 items-center justify-center rounded-md", isSelected ? "bg-accent/15 text-accent" : "bg-elevated/60 text-fg-2")}>{ARCH_ICONS[a.key]}</span>
              <span className={cn("text-sm font-semibold", isSelected ? "text-fg" : "text-fg/90")}>{a.label}</span>
              {isSelected && <Check className="ml-auto h-4 w-4 text-accent" aria-hidden />}
            </div>
            {!compact && <p className="mt-2.5 text-[13px] leading-relaxed text-fg-2">{a.description}</p>}
            <div className={cn("flex flex-wrap items-center gap-1.5", compact ? "mt-1.5" : "mt-3")}>
              {!a.available ? (
                <Badge tone="warn">{a.unavailable_reason ?? "Unavailable"}</Badge>
              ) : (
                <>
                  {compact ? <span className="truncate text-[12px] text-muted">{a.uses_retrieval ? "Uses your catalog" : "No catalog access"}</span>
                    : <span className="truncate font-mono text-[11.5px] text-muted">{a.model}</span>}
                  {a.adapter_freshness === "outdated" && <Badge tone="warn">adapter outdated</Badge>}
                </>
              )}
            </div>
            {!compact && <p className="mt-2 text-[12px] text-muted">{configLine(a)}</p>}
          </button>
        );
      })}
    </div>
  );
}
