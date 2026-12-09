import { cn } from "@/lib/utils";

export function Logo({ className, showText = true }: { className?: string; showText?: boolean }) {
  return (
    <span className={cn("inline-flex items-center gap-2.5", className)}>
      <svg viewBox="0 0 32 32" className="h-7 w-7" aria-hidden>
        <rect width="32" height="32" rx="8" fill="#293235" />
        <path d="M8 22 16 9l8 13" fill="none" stroke="#39E58C" strokeWidth="2.6" strokeLinecap="round" strokeLinejoin="round" />
        <circle cx="16" cy="19" r="2" fill="#39E58C" />
      </svg>
      {showText && <span className="text-[15px] font-semibold tracking-tight text-fg">Academic<span className="text-accent">Advisor</span></span>}
    </span>
  );
}
