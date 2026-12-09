import { Menu, X } from "lucide-react";
import { useEffect, useState } from "react";
import { Link, NavLink, Outlet, useLocation } from "react-router-dom";
import { Logo } from "@/components/Logo";
import { Button } from "@/components/ui";
import { homeFor, useAuth } from "@/contexts/AuthContext";
import { cn } from "@/lib/utils";

const SECTIONS = [{ to: "/", label: "Home" }, { to: "/#features", label: "Features" }, { to: "/#about", label: "About" }];

export function PublicLayout() {
  const { user } = useAuth();
  const location = useLocation();
  const [open, setOpen] = useState(false);

  useEffect(() => setOpen(false), [location.pathname, location.hash]);
  useEffect(() => {
    if (!location.hash) { window.scrollTo({ top: 0 }); return; }
    document.getElementById(location.hash.slice(1))?.scrollIntoView({ behavior: "smooth" });
  }, [location.pathname, location.hash]);

  const sectionLinks = (vertical: boolean) => SECTIONS.map((s) => {
    const active = s.to === "/" ? location.pathname === "/" && !location.hash : `${location.pathname}${location.hash}` === s.to;
    return (
      <NavLink key={s.to} to={s.to} className={cn("rounded-control px-3 py-1.5 text-sm transition-colors", vertical && "block py-2.5",
        active ? "text-fg" : "text-fg-2 hover:text-fg")}>{s.label}</NavLink>
    );
  });

  const actions = user ? (
    <Link to={homeFor(user.role)}><Button size="sm">Open workspace</Button></Link>
  ) : (
    <>
      <Link to="/signin"><Button variant="ghost" size="sm">Sign In</Button></Link>
      <Link to="/signup"><Button size="sm">Sign Up</Button></Link>
    </>
  );

  return (
    <div className="page-glow flex min-h-dvh flex-col">
      <header className="glass sticky top-0 z-20 border-b border-border/60">
        <div className="mx-auto flex h-14 w-full max-w-[1160px] items-center gap-4 px-4 sm:px-6">
          <Link to="/" aria-label="AcademicAdvisor home"><Logo /></Link>
          <nav className="ml-4 hidden items-center gap-1 md:flex" aria-label="Sections">{sectionLinks(false)}</nav>
          <div className="ml-auto hidden items-center gap-2 sm:flex">{actions}</div>
          <Button variant="ghost" size="icon" className="ml-auto sm:ml-0 md:hidden" onClick={() => setOpen((o) => !o)} aria-label={open ? "Close menu" : "Open menu"}>
            {open ? <X className="h-5 w-5" /> : <Menu className="h-5 w-5" />}
          </Button>
        </div>
        {open && (
          <div className="border-t border-border/60 px-4 pb-4 pt-2 md:hidden animate-fade-in">
            <nav aria-label="Sections">{sectionLinks(true)}</nav>
            <div className="mt-3 flex gap-2 sm:hidden">{actions}</div>
          </div>
        )}
      </header>
      <main className="flex-1"><Outlet /></main>
      <footer className="border-t border-border/50">
        <div className="mx-auto flex w-full max-w-[1160px] flex-wrap items-center justify-between gap-2 px-4 py-5 text-[12.5px] text-muted sm:px-6">
          <span>AcademicAdvisor - multi-college AI academic advising</span>
          <span>Qwen3:4B - Ollama - ChromaDB - PEFT-LoRA</span>
        </div>
      </footer>
    </div>
  );
}
