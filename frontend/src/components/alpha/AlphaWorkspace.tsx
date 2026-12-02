'use client';

import { useEffect, useRef, useState } from 'react';
import type { FormEvent } from 'react';
import type { WebWorkerMLCEngine } from '@mlc-ai/web-llm';
import { BrandMark } from '@/components/BrandMark';
import { useTheme } from '@/components/ThemeProvider';

const MODELS = [
  { id: 'Qwen3-4B-q4f16_1-MLC', title: 'Qwen3 4B · recommended',
    revision: 'a5c9fab855e3ccbdfed2e7e69683d75f30332161', memory: '3.4 GB estimated GPU memory' },
  { id: 'Qwen3-0.6B-q4f32_1-MLC', title: 'Qwen3 0.6B · lightweight',
    revision: '9b4f0b05b08c692ea86fe151ea878406ad22f428', memory: '1.9 GB estimated GPU memory' },
] as const;
const BINARY_REVISION = '5b7251f3bdce957be2a7bf73a6f6c560d9874df4';
const STORE = 'lumi_alpha_local_history_v1';
type Turn = { role: 'user' | 'assistant'; content: string };
type Thread = { id: string; title: string; turns: Turn[] };
const newThread = (): Thread => ({ id: crypto.randomUUID(), title: 'New conversation', turns: [] });
const SYSTEM = 'You are an experimental assistant in the Lightworld AI browser Alpha. You are an unqualified Qwen model, not an independently trained Lumi foundation model. Do not invent citations, claim access to current web or Ghana government sources, or claim to execute tools. Be helpful, distinguish uncertainty, and recommend verification for high-stakes decisions. Answer directly and concisely.';

function readHistory(): Thread[] {
  try {
    const raw = localStorage.getItem(STORE);
    if (!raw || raw.length > 2_000_000) return [];
    const data: unknown = JSON.parse(raw);
    if (!Array.isArray(data)) return [];
    return data.filter((t): t is Thread => Boolean(t && typeof t.id === 'string' &&
      typeof t.title === 'string' && Array.isArray(t.turns) && t.turns.length <= 40 &&
      t.turns.every((m: Turn) => m && ['user','assistant'].includes(m.role) &&
        typeof m.content === 'string' && m.content.length <= 8000))).slice(0, 20).map((t) => ({ ...t, turns: t.turns.length % 2 === 0 ? t.turns : t.turns.slice(0, -1) }));
  } catch { return []; }
}

export function AlphaWorkspace() {
  const { theme, setTheme } = useTheme();
  const [modelIndex, setModelIndex] = useState(0);
  const [phase, setPhase] = useState<'idle'|'loading'|'ready'|'error'>('idle');
  const [progress, setProgress] = useState(0);
  const [notice, setNotice] = useState('');
  const [threads, setThreads] = useState<Thread[]>([]);
  const [active, setActive] = useState('');
  const [hydrated, setHydrated] = useState(false);
  const [draft, setDraft] = useState('');
  const [busy, setBusy] = useState(false);
  const [stream, setStream] = useState('');
  const [sidebar, setSidebar] = useState(false);
  const engine = useRef<WebWorkerMLCEngine | null>(null);
  const worker = useRef<Worker | null>(null);
  const generation = useRef(false);
  const epoch = useRef(0);
  const stopped = useRef(false);
  const transcript = useRef<HTMLDivElement>(null);
  const model = MODELS[modelIndex];
  const thread = threads.find((t) => t.id === active);
  useEffect(() => {
    const saved = readHistory();
    const initial = saved.length ? saved : [newThread()];
    setThreads(initial); setActive(initial[0].id); setHydrated(true);
    return () => {
      // Invalidate whichever runtime generation is active at unmount.
      // eslint-disable-next-line react-hooks/exhaustive-deps
      epoch.current++;
      worker.current?.terminate();
    };
  }, []);
  useEffect(() => {
    if (!hydrated) return;
    try { localStorage.setItem(STORE, JSON.stringify(threads)); } catch { /* local history may be unavailable */ }
  }, [threads, hydrated]);
  useEffect(() => { if (transcript.current) transcript.current.scrollTop = transcript.current.scrollHeight; }, [thread?.turns, stream, active]);

  function resetEngine() {
    epoch.current++;
    stopped.current = true;
    worker.current?.terminate();
    worker.current = null; engine.current = null;
    generation.current = false;
    setBusy(false); setStream(''); setPhase('idle'); setProgress(0);
  }

  async function load() {
    if (phase === 'loading' || busy) return;
    resetEngine();
    const job = epoch.current;
    setNotice(''); setPhase('loading');
    try {
      if (!('gpu' in navigator)) throw new Error('WebGPU is unavailable. Use a current Chrome or Edge browser with hardware acceleration enabled.');
      const mlc = await import('@mlc-ai/web-llm');
      if (job !== epoch.current) return;
      const record = mlc.prebuiltAppConfig.model_list.find((m) => m.model_id === model.id);
      if (!record) throw new Error('The pinned model is not registered in the runtime.');
      const pinned = {
        ...record,
        model: 'https://huggingface.co/mlc-ai/' + model.id + '/resolve/' + model.revision + '/',
        model_lib: record.model_lib.replace('/binary-mlc-llm-libs/main/', '/binary-mlc-llm-libs/' + BINARY_REVISION + '/'),
        overrides: { ...record.overrides, context_window_size: 4096 },
      };
      if (!pinned.model_lib.includes(BINARY_REVISION)) throw new Error('Runtime binary revision could not be pinned.');
      const w = new Worker(new URL('./alpha.worker.ts', import.meta.url), { type: 'module' });
      worker.current = w;
      w.addEventListener('error', () => {
        if (job === epoch.current) { resetEngine(); setPhase('error'); setNotice('Browser model worker failed. Try the lightweight model or update your browser.'); }
      });
      const loaded = await mlc.CreateWebWorkerMLCEngine(w, model.id, {
        appConfig: { ...mlc.prebuiltAppConfig, model_list: [pinned] },
        initProgressCallback: (report) => { if (job === epoch.current) { setProgress(Math.round(Math.max(0, Math.min(1, report.progress)) * 100)); setNotice(report.text.slice(0, 240)); } },
      });
      if (job !== epoch.current) { w.terminate(); return; }
      engine.current = loaded;
      setProgress(100); setPhase('ready'); setNotice('Model loaded on this device. Answers are experimental and not source-verified.');
    } catch (err) {
      if (job !== epoch.current) return;
      resetEngine(); setPhase('error');
      setNotice(err instanceof Error ? err.message.slice(0, 500) : 'Model could not load.');
    }
  }

  async function send(event: FormEvent) {
    event.preventDefault();
    const question = draft.trim();
    if (!thread || !engine.current || phase !== 'ready' || generation.current || !question || question.length > 2500) return;
    if (thread.turns.length >= 38) { setNotice('This conversation has reached the local Alpha limit. Start a new chat.'); return; }
    const id = thread.id;
    const job = epoch.current;
    const turns: Turn[] = [...thread.turns, { role: 'user', content: question }];
    generation.current = true; stopped.current = false;
    setBusy(true); setDraft(''); setStream(''); setNotice('');
    setThreads((old) => old.map((t) => t.id === id ? { ...t, title: t.turns.length ? t.title : question.slice(0, 60), turns } : t));
    let answer = '';
    let completed = false;
    try {
      // Keep context bounded; send only complete turns and the latest question.
      const recent: Turn[] = [];
      let size = 0;
      for (const t of turns.slice(-7).reverse()) {
        if (size + t.content.length > 5000) break;
        recent.unshift(t); size += t.content.length;
      }
      while (recent[0]?.role === 'assistant') recent.shift();
      const chunks = await engine.current.chat.completions.create({
        messages: [{ role: 'system', content: SYSTEM }, ...recent],
        stream: true, max_tokens: 384, temperature: 0.3, extra_body: { enable_thinking: false },
      });
      for await (const chunk of chunks) {
        if (job !== epoch.current || stopped.current) break;
        answer += chunk.choices[0]?.delta?.content ?? '';
        setStream(answer);
      }
      if (job !== epoch.current) return;
      if (stopped.current) { setNotice('Generation stopped. Partial output was discarded.'); }
      else if (answer.trim()) {
        setThreads((old) => old.map((t) => t.id === id ? { ...t, turns: [...turns, { role: 'assistant', content: answer.replace(/^\s*<think>\s*<\/think>\s*/, '').slice(0, 8000) }] } : t));
        completed = true;
        setNotice('Experimental response · not verified against sources.');
      } else { setNotice('The model returned no visible answer. Try a shorter prompt.'); }
    } catch (err) {
      if (job === epoch.current) setNotice(err instanceof Error ? err.message.slice(0, 500) : 'Generation failed.');
    } finally {
      if (job === epoch.current) {
        if (!completed) {
          setThreads((old) => old.map((t) => t.id === id ? { ...t, turns: thread.turns } : t));
          setDraft(question);
        }
        generation.current = false; setBusy(false); setStream('');
      }
    }
  }

  function addThread() {
    const next = newThread();
    setThreads((old) => [next, ...old].slice(0, 20)); setActive(next.id); setSidebar(false);
  }

  return (
    <div className="flex h-dvh flex-col overflow-hidden bg-canvas text-ink">
      <div className="border-b border-line bg-surface px-3 py-2 text-center text-xs font-medium">Private Alpha · Browser-local experimental AI · No live knowledge, billing or server inference</div>
      <div className="flex min-h-0 flex-1">
        <aside className={`shrink-0 flex-col border-r border-line bg-surface p-4 lg:flex lg:w-72 ${sidebar ? 'fixed inset-y-0 left-0 z-40 flex w-72 shadow-xl' : 'hidden'}`}>
          <div className="flex items-center gap-3"><BrandMark className="h-9 w-9"/><div className="flex-1"><h1 className="font-semibold">Lightworld AI</h1><p className="text-xs text-muted">Lumi Alpha laboratory</p></div><button className="lg:hidden" onClick={() => setSidebar(false)} aria-label="Close menu">×</button></div>
          <button disabled={busy} onClick={addThread} className="my-4 rounded-lg bg-brand px-4 py-3 text-sm font-medium text-white disabled:opacity-50">+ New chat</button>
          <p className="mb-2 text-xs font-medium uppercase text-muted">Local conversations</p>
          <nav className="min-h-0 flex-1 overflow-y-auto">
            {threads.map((t) => <button disabled={busy} key={t.id} onClick={() => {setActive(t.id);setSidebar(false);}} className={`mb-1 w-full truncate rounded-lg p-3 text-left text-sm ${t.id === active ? 'bg-brand-soft' : 'hover:bg-surface-2'}`}>{t.title}</button>)}
          </nav>
          <button className="my-2 rounded-lg border border-line px-3 py-2 text-sm" onClick={() => setTheme(theme === 'dark' ? 'light' : 'dark')}>Switch appearance</button>
          <button disabled={busy} className="rounded-lg border border-line px-3 py-2 text-sm text-muted" onClick={() => {if (window.confirm('Clear all Alpha conversations stored in this browser?')) { const n = newThread();setThreads([n]);setActive(n.id); }}}>Clear local history</button>
          <a className="mt-3 text-xs text-muted" href="https://lumi.lightworldtech.com/">Return to interface preview</a>
        </aside>
        <main className="flex min-w-0 flex-1 flex-col">
          <header className="flex flex-wrap items-center gap-2 border-b border-line bg-surface p-3 sm:p-4">
            <button className="lg:hidden rounded border border-line px-2 py-1" onClick={() => setSidebar(true)}>Menu</button>
            <span className="min-w-0 flex-1 truncate text-sm font-semibold">{thread?.title ?? 'New conversation'}</span>
            <span className="rounded-full border border-line px-3 py-1 text-xs">{phase === 'ready' ? 'Local model ready' : phase === 'loading' ? 'Loading model' : 'Model not loaded'}</span>
          </header>
          <div className="shrink-0 border-b border-line bg-surface px-4 py-3">
            <div className="mx-auto flex max-w-3xl flex-wrap items-center gap-2">
              <select aria-label="Experimental model" value={modelIndex} disabled={busy || phase === 'loading' || phase === 'ready'} onChange={(e) => setModelIndex(Number(e.target.value))} className="min-w-0 flex-1 rounded-lg border border-line bg-canvas p-2 text-sm">
                {MODELS.map((m, i) => <option value={i} key={m.id}>{m.title}</option>)}
              </select>
              {phase === 'ready' || phase === 'loading' ? <button disabled={busy} className="rounded-lg border border-line px-3 py-2 text-sm disabled:opacity-50" onClick={resetEngine}>{phase === 'loading' ? 'Cancel download' : 'Unload model'}</button> : <button className="rounded-lg bg-brand px-4 py-2 text-sm font-medium text-white" onClick={() => void load()}>Load model</button>}
              <p className="w-full text-xs text-muted">{model.memory}. Initial download from Hugging Face may be several GB. WebGPU required; no server API charges.</p>
              {phase === 'loading' && <progress className="w-full" value={progress} max={100} aria-label="Model loading progress"/>}
              {notice && <p role="status" className="w-full break-words text-xs text-muted">{notice}</p>}
            </div>
          </div>
          <div ref={transcript} className="min-h-0 flex-1 overflow-y-auto px-4 py-6" aria-label="Conversation">
            <div className="mx-auto flex max-w-3xl flex-col gap-5">
              {!thread?.turns.length && <div className="py-10 text-center"><BrandMark className="mx-auto h-14 w-14"/><h2 className="mt-5 text-xl font-semibold">Talk to Lumi Alpha</h2><p className="mx-auto mt-2 max-w-md text-sm text-muted">Load an experimental model to begin a real conversation on your device. Answers may be inaccurate. Do not enter confidential or high-stakes information.</p></div>}
              {thread?.turns.map((m, i) => <article key={i} className={m.role === 'user' ? 'ml-auto max-w-[85%] rounded-2xl bg-brand-soft px-4 py-3' : 'rounded-xl border border-line bg-surface px-4 py-3'}><p className="mb-1 text-xs font-medium text-muted">{m.role === 'user' ? 'You' : 'Experimental model · not source-grounded'}</p><p className="whitespace-pre-wrap break-words text-sm leading-relaxed">{m.content}</p></article>)}
              {busy && <article className="rounded-xl border border-line bg-surface p-4"><p className="mb-2 text-xs text-muted">Generating · unverified</p><p className="whitespace-pre-wrap break-words text-sm">{stream || 'Processing your question…'}</p></article>}
            </div>
          </div>
          <form onSubmit={(e) => void send(e)} className="border-t border-line bg-surface p-4">
            <div className="mx-auto flex max-w-3xl items-end gap-2">
              <textarea aria-label="Ask Lumi" maxLength={2500} rows={2} disabled={phase !== 'ready' || busy} value={draft} onChange={(e) => setDraft(e.target.value)} placeholder={phase === 'ready' ? 'Ask Lumi Alpha a question' : 'Load a model to start chatting'} className="min-w-0 flex-1 resize-none rounded-xl border border-line bg-canvas px-3 py-3 text-sm"/>
              {busy ? <button type="button" onClick={() => {stopped.current = true;engine.current?.interruptGenerate();}} className="rounded-xl border border-line px-4 py-3 text-sm">Stop</button> : <button disabled={phase !== 'ready' || !draft.trim()} className="rounded-xl bg-brand px-5 py-3 text-sm font-medium text-white disabled:opacity-50">Send</button>}
            </div>
            <p className="mx-auto mt-2 max-w-3xl text-xs text-muted">Conversation history stays in this browser. No uploads, accounts, source citations, verified tools or subscriptions are connected.</p>
          </form>
        </main>
      </div>
    </div>
  );
}
