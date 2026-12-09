import {
  ArrowRight, BookOpen, Database, FileSpreadsheet, Gauge, GitBranch, Layers, MessageSquare, Search, ShieldCheck, GitMerge,
} from "lucide-react";
import type { ReactNode } from "react";
import { Link } from "react-router-dom";
import { Badge, Button, Card } from "@/components/ui";

const STUDENT_FEATURES: { title: string; text: string; icon: ReactNode }[] = [
  { title: "Course discovery", text: "Search your college's full catalog by code or title, with credits, terms and descriptions.", icon: <BookOpen className="h-5 w-5" /> },
  { title: "Prerequisite checking", text: "See exactly what a course requires, which options are alternatives, and what it unlocks next.", icon: <GitBranch className="h-5 w-5" /> },
  { title: "Advising chat", text: "Ask in plain language. Answers come from your college's catalog, cite the records used, and say when the catalog has no answer.", icon: <MessageSquare className="h-5 w-5" /> },
];

const COLLEGE_FEATURES: { title: string; text: string; icon: ReactNode }[] = [
  { title: "Bring your own catalog", text: "Upload CSV, Excel, JSON or PDF in your own column layout. Uncertain columns are shown to you to confirm.", icon: <FileSpreadsheet className="h-5 w-5" /> },
  { title: "Versioned and reversible", text: "Each upload is validated and indexed as its own version. Publish when verified; roll back in one step.", icon: <Database className="h-5 w-5" /> },
  { title: "Isolated per college", text: "Students, administrators, data and models belong to one college and are never visible to another.", icon: <ShieldCheck className="h-5 w-5" /> },
  { title: "Measured, not assumed", text: "Correctness, hallucination and latency are recorded from real runs. Experiments that have not run say pending.", icon: <Gauge className="h-5 w-5" /> },
];

const ARCHITECTURES = [
  { name: "Prompt-Only", text: "The base model alone - the baseline.", icon: <MessageSquare className="h-4 w-4" /> },
  { name: "RAG", text: "Answers from retrieved catalog records.", icon: <Search className="h-4 w-4" /> },
  { name: "PEFT-LoRA", text: "A LoRA adapter fine-tuned on the catalog.", icon: <Layers className="h-4 w-4" /> },
  { name: "Hybrid", text: "The adapted model answering from retrieved records.", icon: <GitMerge className="h-4 w-4" /> },
];

function Feature({ title, text, icon }: { title: string; text: string; icon: ReactNode }) {
  return (
    <div className="flex gap-4">
      <span className="mt-0.5 flex h-10 w-10 shrink-0 items-center justify-center rounded-control bg-accent/10 text-accent">{icon}</span>
      <div>
        <h3 className="text-[15px] font-semibold">{title}</h3>
        <p className="mt-1 text-[14px] leading-relaxed text-fg-2">{text}</p>
      </div>
    </div>
  );
}

export default function Landing() {
  return (
    <div className="mx-auto w-full max-w-[1160px] px-4 sm:px-6">
      <section className="pb-16 pt-16 sm:pt-24 animate-fade-in">
        <Badge tone="success" dot>Multi-college AI academic advising</Badge>
        <h1 className="mt-5 max-w-3xl text-4xl font-bold leading-[1.08] tracking-tight sm:text-[52px]">
          Course guidance grounded in <span className="text-accent">your college's catalog</span>.
        </h1>
        <p className="mt-5 max-w-2xl text-[17px] leading-relaxed text-fg-2">
          AcademicAdvisor helps students discover courses, check prerequisites and plan with an AI advisor that answers from
          their own college's published data. Each college brings its catalog in its own format and keeps it separate from every other college.
        </p>
        <div className="mt-8 flex flex-wrap gap-3">
          <Link to="/signup"><Button size="lg">Get Started<ArrowRight className="h-4 w-4" /></Button></Link>
          <Link to="/signin"><Button size="lg" variant="secondary">Sign In</Button></Link>
        </div>
      </section>

      <section id="features" aria-labelledby="features-heading" className="scroll-mt-20 pb-16">
        <h2 id="features-heading" className="text-2xl font-bold tracking-tight">Features</h2>
        <p className="mt-2 max-w-2xl text-sm text-fg-2">For students</p>
        <div className="mt-5 grid gap-x-10 gap-y-8 md:grid-cols-3">
          {STUDENT_FEATURES.map((f) => <Feature key={f.title} {...f} />)}
        </div>
        <p className="mt-12 max-w-2xl text-sm text-fg-2">For colleges</p>
        <div className="mt-5 grid gap-x-10 gap-y-8 sm:grid-cols-2">
          {COLLEGE_FEATURES.map((f) => <Feature key={f.title} {...f} />)}
        </div>
      </section>

      <section id="about" aria-labelledby="about-heading" className="scroll-mt-20 pb-20">
        <h2 id="about-heading" className="text-2xl font-bold tracking-tight">About</h2>
        <p className="mt-3 max-w-3xl text-[15px] leading-relaxed text-fg-2">
          AcademicAdvisor is also a research platform. Every college can compare four ways of answering academic questions with the
          same local Qwen3:4B model, running on its own hardware, and see correctness, hallucination and latency side by side.
        </p>
        <div className="mt-6 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          {ARCHITECTURES.map((a) => (
            <Card key={a.name} className="p-4 transition-colors hover:border-accent/40">
              <div className="flex items-center gap-2.5">
                <span className="flex h-7 w-7 items-center justify-center rounded-md bg-accent/10 text-accent">{a.icon}</span>
                <h3 className="text-sm font-semibold">{a.name}</h3>
              </div>
              <p className="mt-2 text-[13px] leading-relaxed text-fg-2">{a.text}</p>
            </Card>
          ))}
        </div>
        <Card className="mt-10 flex flex-wrap items-center justify-between gap-4 p-6">
          <div>
            <p className="text-lg font-semibold">Ready to start?</p>
            <p className="mt-1 text-sm text-fg-2">Students join with their college email. Colleges apply and are reviewed before activation.</p>
          </div>
          <div className="flex gap-2">
            <Link to="/signup"><Button>Sign Up</Button></Link>
            <Link to="/signin"><Button variant="secondary">Sign In</Button></Link>
          </div>
        </Card>
      </section>
    </div>
  );
}
