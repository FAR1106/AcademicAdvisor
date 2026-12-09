import { Fragment, type ReactNode } from "react";

/** Renders the small subset of Markdown that model answers use, as React nodes (no raw HTML). */
function inline(text: string, keyPrefix: string): ReactNode[] {
  const nodes: ReactNode[] = [];
  const pattern = /(\*\*[^*\n]+\*\*|`[^`\n]+`|\*[^*\s][^*\n]*\*)/g;
  let last = 0;
  let match: RegExpExecArray | null;
  let i = 0;
  while ((match = pattern.exec(text)) !== null) {
    if (match.index > last) nodes.push(text.slice(last, match.index));
    const token = match[0];
    const key = `${keyPrefix}-${i++}`;
    if (token.startsWith("**")) nodes.push(<strong key={key} className="font-semibold text-fg">{token.slice(2, -2)}</strong>);
    else if (token.startsWith("`")) nodes.push(<code key={key} className="rounded bg-elevated/70 px-1.5 py-0.5 font-mono text-[0.88em]">{token.slice(1, -1)}</code>);
    else nodes.push(<em key={key}>{token.slice(1, -1)}</em>);
    last = match.index + token.length;
  }
  if (last < text.length) nodes.push(text.slice(last));
  return nodes;
}

export function RichText({ text }: { text: string }) {
  const blocks: ReactNode[] = [];
  const lines = text.replace(/\r\n/g, "\n").split("\n");
  let i = 0;
  let key = 0;
  while (i < lines.length) {
    const line = lines[i];
    if (!line.trim()) { i++; continue; }
    const bullet = /^\s*[-*•]\s+/;
    const numbered = /^\s*\d+[.)]\s+/;
    const heading = /^\s*#{1,4}\s+(.*)$/.exec(line);
    if (heading) {
      blocks.push(<p key={key++} className="font-semibold text-fg">{inline(heading[1], `h${key}`)}</p>);
      i++;
    } else if (bullet.test(line) || numbered.test(line)) {
      const ordered = numbered.test(line);
      const test = ordered ? numbered : bullet;
      const items: string[] = [];
      while (i < lines.length && test.test(lines[i])) { items.push(lines[i].replace(test, "")); i++; }
      const List = ordered ? "ol" : "ul";
      blocks.push(
        <List key={key++} className={ordered ? "list-decimal space-y-1 pl-5" : "list-disc space-y-1 pl-5 marker:text-muted"}>
          {items.map((item, n) => <li key={n}>{inline(item, `l${key}-${n}`)}</li>)}
        </List>,
      );
    } else {
      const para: string[] = [];
      while (i < lines.length && lines[i].trim() && !bullet.test(lines[i]) && !numbered.test(lines[i]) && !/^\s*#{1,4}\s+/.test(lines[i])) {
        para.push(lines[i]);
        i++;
      }
      blocks.push(
        <p key={key++}>
          {para.map((p, n) => <Fragment key={n}>{n > 0 && <br />}{inline(p, `p${key}-${n}`)}</Fragment>)}
        </p>,
      );
    }
  }
  return <div className="space-y-2.5 text-[15px] leading-[1.65] text-fg/95">{blocks}</div>;
}
