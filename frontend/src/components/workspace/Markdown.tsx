'use client';

import { useEffect, useRef, useState } from 'react';
import type { ReactNode } from 'react';
import { cn } from '@/lib/cn';
import { Icon } from '@/components/ui/Icon';

/**
 * Hand-rolled, dependency-free Markdown renderer for a safe subset of
 * Markdown (ATX headings, fenced code, math, GFM tables, lists, quotes).
 *
 * Security model: the parser only ever produces React elements from the
 * source text - no dangerouslySetInnerHTML, no string-to-HTML step - so raw
 * HTML in the content renders as literal text and markup injection is
 * impossible by construction. Links only resolve for http/https schemes;
 * javascript:, data:, etc. stay literal text.
 */

export interface MarkdownProps {
  content: string;
}

/* ---------- inline tokenizer ---------- */

type InlineToken =
  | { kind: 'text'; text: string }
  | { kind: 'code'; text: string }
  | { kind: 'math'; text: string; display: boolean }
  | { kind: 'strong'; text: string }
  | { kind: 'em'; text: string }
  | { kind: 'del'; text: string }
  | { kind: 'link'; text: string; url: string };

const FENCE = '```';
const FENCE_CLOSE_RE = /^`{3,}\s*$/;
const HEADING_RE = /^(#{1,4})\s+(.*)$/;
const HR_RE = /^(?:-{3,}|\*{3,}|_{3,})$/;
const LIST_ITEM_RE = /^(\s*)([-*+]|\d+[.)])\s+(.*)$/;
const SEPARATOR_CELL_RE = /^:?-{3,}:?$/;
const HTTP_URL_RE = /^https?:\/\/\S+$/i;

function isWhitespaceChar(ch: string): boolean {
  return ch === ' ' || ch === '\t' || ch === '\n' || ch === '\r' || ch === '\f' || ch === '\v';
}

/** Emphasis-style spans need a non-empty body with no padding whitespace. */
function isEmphasisContent(content: string): boolean {
  return content.length > 0 && !isWhitespaceChar(content[0]) && !isWhitespaceChar(content[content.length - 1]);
}

/** Math spans additionally stay on a single line (inline math only). */
function isMathContent(content: string): boolean {
  return isEmphasisContent(content) && !content.includes('\n');
}

interface PairMatch {
  close: number;
  content: string;
}

/** Matches `delim ... delim` starting at i; null unless a valid closer exists. */
function matchPair(text: string, i: number, delim: string, isValid: (content: string) => boolean): PairMatch | null {
  const close = text.indexOf(delim, i + delim.length);
  if (close === -1) return null;
  const content = text.slice(i + delim.length, close);
  return isValid(content) ? { close, content } : null;
}

/**
 * Single left-to-right scan. Openers are tried in a fixed priority order
 * (code > math > bold > strike > italic > link); a failed match always
 * emits one literal character, so the loop always terminates. Span content
 * is re-tokenized recursively by renderInline, so formatting composes.
 */
function tokenizeInline(text: string): InlineToken[] {
  const tokens: InlineToken[] = [];
  let literal = '';
  let i = 0;

  const flush = (): void => {
    if (literal.length > 0) {
      tokens.push({ kind: 'text', text: literal });
      literal = '';
    }
  };

  while (i < text.length) {
    const ch = text[i];

    if (ch === '`') {
      const m = matchPair(text, i, '`', (c) => c.length > 0);
      if (m) {
        flush();
        tokens.push({ kind: 'code', text: m.content });
        i = m.close + 1;
        continue;
      }
      literal += ch;
      i += 1;
      continue;
    }

    if (ch === '$') {
      const display = text.startsWith('$$', i);
      const m = matchPair(text, i, display ? '$$' : '$', isMathContent);
      if (m) {
        flush();
        tokens.push({ kind: 'math', text: m.content, display });
        i = m.close + (display ? 2 : 1);
        continue;
      }
      literal += ch;
      i += 1;
      continue;
    }

    if (ch === '*') {
      // ***text*** renders as bold wrapping italic: the payload is wrapped
      // back in single stars so the recursive pass re-parses it as <em>.
      const tri = matchPair(text, i, '***', (c) => isEmphasisContent(c) && !c.includes('*'));
      if (tri && text[i + 3] !== '*') {
        flush();
        tokens.push({ kind: 'strong', text: `*${tri.content}*` });
        i = tri.close + 3;
        continue;
      }
      const bi = matchPair(text, i, '**', isEmphasisContent);
      if (bi) {
        flush();
        tokens.push({ kind: 'strong', text: bi.content });
        i = bi.close + 2;
        continue;
      }
      const em = matchPair(text, i, '*', isEmphasisContent);
      if (em) {
        flush();
        tokens.push({ kind: 'em', text: em.content });
        i = em.close + 1;
        continue;
      }
      literal += ch;
      i += 1;
      continue;
    }

    if (ch === '~') {
      const m = matchPair(text, i, '~~', isEmphasisContent);
      if (m) {
        flush();
        tokens.push({ kind: 'del', text: m.content });
        i = m.close + 2;
        continue;
      }
      literal += ch;
      i += 1;
      continue;
    }

    if (ch === '_') {
      // Underscore emphasis additionally rejects intraword occurrences,
      // so snake_case identifiers stay literal.
      const prev = i > 0 ? text[i - 1] : '';
      const m = matchPair(text, i, '_', isEmphasisContent);
      const next = m !== null && m.close + 1 < text.length ? text[m.close + 1] : '';
      const intraword =
        (prev !== '' && /[0-9A-Za-z]/.test(prev)) || (next !== '' && /[0-9A-Za-z]/.test(next));
      if (m !== null && !intraword && !m.content.includes('_')) {
        flush();
        tokens.push({ kind: 'em', text: m.content });
        i = m.close + 1;
        continue;
      }
      literal += ch;
      i += 1;
      continue;
    }

    if (ch === '[') {
      const closeBracket = text.indexOf(']', i + 1);
      if (closeBracket !== -1 && text[closeBracket + 1] === '(') {
        // URLs may contain balanced parentheses, so scan with a depth counter.
        let depth = 0;
        let closeParen = -1;
        let j = closeBracket + 2;
        while (j < text.length) {
          const cj = text[j];
          if (cj === '(') depth += 1;
          else if (cj === ')') {
            if (depth === 0) {
              closeParen = j;
              break;
            }
            depth -= 1;
          }
          j += 1;
        }
        if (closeParen !== -1) {
          const linkText = text.slice(i + 1, closeBracket);
          const url = text.slice(closeBracket + 2, closeParen).trim();
          if (HTTP_URL_RE.test(url)) {
            flush();
            tokens.push({ kind: 'link', text: linkText, url });
            i = closeParen + 1;
            continue;
          }
          // Non-http(s) scheme (javascript:, data:, mailto:, ...): the whole
          // construct stays plain literal text - it never becomes a link.
          flush();
          tokens.push({ kind: 'text', text: text.slice(i, closeParen + 1) });
          i = closeParen + 1;
          continue;
        }
      }
      literal += ch;
      i += 1;
      continue;
    }

    literal += ch;
    i += 1;
  }

  flush();
  return tokens;
}

/** Tokenizes text and renders it as React nodes (recursively composing spans). */
export function renderInline(text: string, keyPrefix: string): ReactNode {
  const tokens = tokenizeInline(text);
  return tokens.map((token, idx): ReactNode => {
    const key = `${keyPrefix}-${idx}`;
    switch (token.kind) {
      case 'text':
        return token.text;
      case 'code':
        return (
          <code key={key} className="rounded border border-line bg-canvas px-1 py-0.5 font-mono text-[13px] not-italic text-ink">
            {token.text}
          </code>
        );
      case 'math':
        return (
          <code
            key={key}
            data-testid={token.display ? 'math-display' : 'math-inline'}
            aria-label="math notation"
            className="rounded border border-line bg-canvas px-1 py-0.5 font-mono text-[13px] not-italic text-brand"
          >
            {token.text}
          </code>
        );
      case 'strong':
        return (
          <strong key={key} className="font-semibold">
            {renderInline(token.text, key)}
          </strong>
        );
      case 'em':
        return <em key={key}>{renderInline(token.text, key)}</em>;
      case 'del':
        return <del key={key}>{renderInline(token.text, key)}</del>;
      case 'link':
        return (
          <a key={key} href={token.url} target="_blank" rel="noopener noreferrer" className="text-brand underline underline-offset-2">
            {renderInline(token.text, key)}
          </a>
        );
      default:
        return null;
    }
  });
}

/* ---------- block parser ---------- */

interface RawListItem {
  marker: 'ul' | 'ol';
  depth: number;
  text: string;
}

interface ListEntry {
  marker: 'ul' | 'ol';
  text: string;
}

interface ListItemNode {
  text: string;
  children: ListEntry[];
}

type Block =
  | { kind: 'heading'; level: number; text: string }
  | { kind: 'code'; lang: string; code: string }
  | { kind: 'math'; tex: string }
  | { kind: 'table'; header: string[]; rows: string[][] }
  | { kind: 'list'; ordered: boolean; start: number; items: ListItemNode[] }
  | { kind: 'blockquote'; lines: string[] }
  | { kind: 'hr' }
  | { kind: 'paragraph'; text: string };

function splitTableRow(row: string): string[] {
  let s = row.trim();
  if (s.startsWith('|')) s = s.slice(1);
  if (s.endsWith('|')) s = s.slice(0, -1);
  return s.split('|').map((cell) => cell.trim());
}

function isTableSeparator(row: string): boolean {
  const cells = splitTableRow(row);
  return cells.length > 0 && cells.every((cell) => SEPARATOR_CELL_RE.test(cell));
}

/** A GFM table starts where a piped row is followed by a matching separator row. */
function isTableStart(lines: string[], i: number): boolean {
  if (i + 1 >= lines.length) return false;
  const line = lines[i];
  const next = lines[i + 1];
  if (!line.includes('|') || !next.includes('|')) return false;
  const header = splitTableRow(line);
  return header.length > 0 && isTableSeparator(next) && splitTableRow(next).length === header.length;
}

/** Nesting: items indented by 2+ spaces attach to the previous top-level item. */
function buildListTree(raw: RawListItem[]): ListItemNode[] {
  const items: ListItemNode[] = [];
  for (const entry of raw) {
    if (entry.depth === 1 && items.length > 0) {
      items[items.length - 1].children.push({ marker: entry.marker, text: entry.text });
    } else {
      items.push({ text: entry.text, children: [] });
    }
  }
  return items;
}

/** True when line i opens a non-paragraph block (used to close paragraphs). */
function opensBlock(lines: string[], i: number): boolean {
  const trimmed = lines[i].trim();
  if (
    trimmed === '' ||
    trimmed.startsWith(FENCE) ||
    trimmed === '$$' ||
    HEADING_RE.test(trimmed) ||
    HR_RE.test(trimmed) ||
    trimmed.startsWith('>') ||
    LIST_ITEM_RE.test(lines[i])
  ) {
    return true;
  }
  if (trimmed.startsWith('$$') && trimmed.endsWith('$$') && trimmed.length > 4) {
    return true;
  }
  return isTableStart(lines, i);
}

function parseBlocks(lines: string[]): Block[] {
  const blocks: Block[] = [];
  let i = 0;

  while (i < lines.length) {
    const line = lines[i];
    const trimmed = line.trim();

    if (trimmed === '') {
      i += 1;
      continue;
    }

    // Fenced code block (```lang ... ```), tolerant of a missing close fence.
    if (trimmed.startsWith(FENCE)) {
      const lang = trimmed.slice(FENCE.length).trim();
      const body: string[] = [];
      i += 1;
      while (i < lines.length && !FENCE_CLOSE_RE.test(lines[i].trim())) {
        body.push(lines[i]);
        i += 1;
      }
      if (i < lines.length) i += 1;
      blocks.push({ kind: 'code', lang, code: body.join('\n') });
      continue;
    }

    // Display math: $$ on its own line opens a block closed by another $$.
    if (trimmed === '$$') {
      const body: string[] = [];
      i += 1;
      while (i < lines.length && lines[i].trim() !== '$$') {
        body.push(lines[i]);
        i += 1;
      }
      if (i < lines.length) i += 1;
      blocks.push({ kind: 'math', tex: body.join('\n') });
      continue;
    }

    // Single-line display math $$...$$.
    if (
      trimmed.startsWith('$$') &&
      trimmed.endsWith('$$') &&
      trimmed.length > 4 &&
      !trimmed.slice(2, -2).includes('$$')
    ) {
      blocks.push({ kind: 'math', tex: trimmed.slice(2, -2) });
      i += 1;
      continue;
    }

    // ATX heading: #..#### (level 1 renders as <h2>, 2 as <h3>, 3/4 as <h4>).
    const headingMatch = HEADING_RE.exec(trimmed);
    if (headingMatch !== null) {
      blocks.push({ kind: 'heading', level: headingMatch[1].length, text: headingMatch[2].trim() });
      i += 1;
      continue;
    }

    // Horizontal rule: --- / *** / ___ on its own line. Separator rows always
    // contain pipes (or have unequal cell counts), so they never reach here.
    if (HR_RE.test(trimmed)) {
      blocks.push({ kind: 'hr' });
      i += 1;
      continue;
    }

    // Blockquote: consecutive ">" lines, re-parsed recursively as blocks.
    if (trimmed.startsWith('>')) {
      const quoteLines: string[] = [];
      while (i < lines.length && lines[i].trim().startsWith('>')) {
        let inner = lines[i].trim().slice(1);
        if (inner.startsWith(' ')) inner = inner.slice(1);
        quoteLines.push(inner);
        i += 1;
      }
      blocks.push({ kind: 'blockquote', lines: quoteLines });
      continue;
    }

    // GFM table: header row + separator row + body rows.
    if (isTableStart(lines, i)) {
      const header = splitTableRow(trimmed);
      i += 2;
      const rows: string[][] = [];
      while (i < lines.length) {
        const rowTrim = lines[i].trim();
        if (rowTrim === '' || !rowTrim.includes('|')) break;
        rows.push(splitTableRow(lines[i]));
        i += 1;
      }
      blocks.push({ kind: 'table', header, rows });
      continue;
    }

    // List: consecutive list lines, one nesting level via 2-space indent.
    if (LIST_ITEM_RE.test(line)) {
      const raw: RawListItem[] = [];
      let start = 1;
      while (i < lines.length) {
        const m = LIST_ITEM_RE.exec(lines[i]);
        if (m === null) break;
        const marker: 'ul' | 'ol' = /^\d/.test(m[2]) ? 'ol' : 'ul';
        if (raw.length === 0 && marker === 'ol') start = Number.parseInt(m[2], 10);
        raw.push({ marker, depth: m[1].length >= 2 ? 1 : 0, text: m[3].trim() });
        i += 1;
      }
      const ordered = raw.length > 0 && raw[0].marker === 'ol';
      blocks.push({ kind: 'list', ordered, start, items: buildListTree(raw) });
      continue;
    }

    // Paragraph: consecutive plain lines joined by spaces (newlines collapse).
    const paraLines: string[] = [line];
    i += 1;
    while (i < lines.length) {
      if (opensBlock(lines, i)) break;
      paraLines.push(lines[i]);
      i += 1;
    }
    blocks.push({ kind: 'paragraph', text: paraLines.join(' ') });
  }

  return blocks;
}

/* ---------- copy button (the only stateful piece of the renderer) ---------- */

async function copyText(text: string): Promise<boolean> {
  try {
    if (typeof navigator !== 'undefined') {
      await navigator.clipboard.writeText(text);
      return true;
    }
  } catch {
    // Clipboard API missing or rejected - fall through to the legacy path.
  }
  try {
    if (typeof document === 'undefined') return false;
    const area = document.createElement('textarea');
    area.value = text;
    area.setAttribute('readonly', '');
    area.style.position = 'fixed';
    area.style.top = '-9999px';
    document.body.appendChild(area);
    area.select();
    const ok = document.execCommand('copy');
    document.body.removeChild(area);
    return ok;
  } catch {
    return false;
  }
}

function CodeBlock({ lang, code }: { lang: string; code: string }) {
  const [copied, setCopied] = useState(false);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => {
    return () => {
      if (timer.current !== null) clearTimeout(timer.current);
    };
  }, []);

  const handleCopy = (): void => {
    void copyText(code).then((ok) => {
      if (!ok) return;
      setCopied(true);
      if (timer.current !== null) clearTimeout(timer.current);
      timer.current = setTimeout(() => setCopied(false), 1500);
    });
  };

  return (
    <div data-testid="code-block" className="overflow-hidden rounded-lg border border-line bg-canvas">
      <div className="flex items-center justify-between gap-2 border-b border-line bg-surface px-3 py-1.5">
        <span className="font-mono text-[10px] uppercase tracking-wider text-muted">
          {lang.length > 0 ? lang : 'code'}
        </span>
        <button
          type="button"
          onClick={handleCopy}
          data-testid="code-copy-button"
          aria-label="Copy code"
          className={cn(
            'inline-flex items-center gap-1 rounded-md border px-1.5 py-0.5 font-mono text-[10px] transition-colors',
            copied ? 'border-brand/50 text-brand' : 'border-line text-muted hover:border-brand/50 hover:text-brand'
          )}
        >
          {copied && <Icon name="check" size="sm" />}
          {copied ? 'Copied' : 'Copy'}
        </button>
      </div>
      <pre className="overflow-x-auto break-normal whitespace-pre p-3 font-mono text-xs leading-relaxed text-ink">
        <code>{code}</code>
      </pre>
    </div>
  );
}

/* ---------- block renderer ---------- */

function renderNestedList(children: ListEntry[], keyPrefix: string): ReactNode {
  const ordered = children[0].marker === 'ol';
  const items = children.map((child, idx) => (
    <li key={`${keyPrefix}-${idx}`}>{renderInline(child.text, `${keyPrefix}-${idx}`)}</li>
  ));
  return ordered ? (
    <ol className="mt-1 list-decimal space-y-1 pl-5">{items}</ol>
  ) : (
    <ul className="mt-1 list-disc space-y-1 pl-5">{items}</ul>
  );
}

function renderBlocks(blocks: Block[], keyPrefix: string): ReactNode[] {
  return blocks.map((block, idx): ReactNode => {
    const key = `${keyPrefix}-${idx}`;
    switch (block.kind) {
      case 'heading':
        return block.level === 1 ? (
          <h2 key={key} className="mt-3 mb-1 text-base font-semibold">
            {renderInline(block.text, key)}
          </h2>
        ) : block.level === 2 ? (
          <h3 key={key} className="mt-2 mb-1 text-sm font-semibold">
            {renderInline(block.text, key)}
          </h3>
        ) : (
          <h4 key={key} className="mt-2 mb-1 text-sm font-semibold">
            {renderInline(block.text, key)}
          </h4>
        );
      case 'code':
        return <CodeBlock key={key} lang={block.lang} code={block.code} />;
      case 'math':
        return (
          <pre
            key={key}
            data-testid="math-display"
            aria-label="math notation"
            className="overflow-x-auto break-normal whitespace-pre rounded-lg border border-line bg-canvas px-3 py-2 font-mono text-sm not-italic leading-relaxed text-brand"
          >
            {block.tex}
          </pre>
        );
      case 'table':
        return (
          <div key={key} data-testid="markdown-table" className="min-w-0 overflow-x-auto">
            <table className="w-full border-collapse text-xs">
              <thead>
                <tr>
                  {block.header.map((cell, ci) => (
                    <th key={ci} scope="col" className="border border-line bg-surface px-2 py-1.5 text-left font-semibold">
                      {renderInline(cell, `${key}-h${ci}`)}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {block.rows.map((row, ri) => (
                  <tr key={ri}>
                    {block.header.map((_, ci) => (
                      <td key={ci} className="border border-line px-2 py-1.5">
                        {renderInline(ci < row.length ? row[ci] : '', `${key}-r${ri}c${ci}`)}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        );
      case 'list': {
        const items = block.items.map((item, ii) => (
          <li key={`${key}-i${ii}`}>
            {renderInline(item.text, `${key}-i${ii}`)}
            {item.children.length > 0 && renderNestedList(item.children, `${key}-i${ii}-n`)}
          </li>
        ));
        return block.ordered ? (
          <ol key={key} start={block.start} className="list-decimal space-y-1 pl-5">
            {items}
          </ol>
        ) : (
          <ul key={key} className="list-disc space-y-1 pl-5">
            {items}
          </ul>
        );
      }
      case 'blockquote':
        return (
          <blockquote key={key} className="flex flex-col gap-1.5 border-l-2 border-line pl-3 text-muted italic">
            {renderBlocks(parseBlocks(block.lines), `${key}-q`)}
          </blockquote>
        );
      case 'hr':
        return <hr key={key} className="border-line" />;
      case 'paragraph':
        return (
          <p key={key} className="break-words">
            {renderInline(block.text, key)}
          </p>
        );
      default:
        return null;
    }
  });
}

/** Renders a safe subset of Markdown (see module doc). Client component. */
export function Markdown({ content }: MarkdownProps) {
  const lines = content.split('\n').map((line) => line.replace(/\r$/, ''));
  const blocks = parseBlocks(lines);
  return (
    <div
      data-testid="markdown-body"
      className="flex min-w-0 flex-col gap-2 break-words text-sm leading-relaxed text-ink"
    >
      {renderBlocks(blocks, 'md')}
    </div>
  );
}

export default Markdown;
