/** Client-side mirror of the backend password policy (backend/app/auth/security.py). The server stays authoritative. */
export interface PasswordCheck { ok: boolean; score: 0 | 1 | 2 | 3 | 4; label: string; problem: string | null }

export function checkPassword(password: string, email = "", name = ""): PasswordCheck {
  const classes = [/[a-z]/, /[A-Z]/, /\d/, /[^A-Za-z0-9]/].filter((r) => r.test(password)).length;
  const low = password.toLowerCase();
  const local = email.split("@")[0]?.toLowerCase() ?? "";
  let problem: string | null = null;
  if (password.length < 8) problem = "Use at least 8 characters.";
  else if (new Set(password).size < 4) problem = "Use a less repetitive password.";
  else if (password.length < 14 && classes < 3) problem = "Use three of: lowercase, uppercase, numbers, symbols (or 14+ characters).";
  else if (local.length >= 4 && low.includes(local)) problem = "Don't include your email address.";
  else if (name.split(/\s+/).some((p) => p.length >= 4 && low.includes(p.toLowerCase()))) problem = "Don't include your name.";
  const lengthPoints = password.length >= 16 ? 2 : password.length >= 12 ? 1 : 0;
  const raw = problem ? (password.length ? 1 : 0) : Math.min(4, 2 + lengthPoints + (classes === 4 ? 1 : 0) - 1);
  const score = Math.max(0, Math.min(4, raw)) as PasswordCheck["score"];
  const label = !password ? "" : problem ? "Too weak" : ["Too weak", "Weak", "Fair", "Good", "Strong"][score];
  return { ok: !problem, score, label, problem };
}

export function parseDomains(text: string): string[] {
  return Array.from(new Set(text.split(/[\s,;]+/).map((d) => d.trim().toLowerCase().replace(/^@/, "")).filter(Boolean)));
}
