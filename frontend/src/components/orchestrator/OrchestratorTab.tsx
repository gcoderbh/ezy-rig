import { useEffect, useRef, useState } from 'react';
import {
  Bot,
  CheckCircle2,
  Loader2,
  Paperclip,
  RotateCcw,
  Send,
  Square,
  Wrench,
  XCircle,
} from 'lucide-react';
import { api, postSse } from '../../lib';
import { useStudioStore } from '../../store';
import type { ArtifactPreview, ChatMessage, ToolStatusItem } from '../../types';

const WORKFLOW_PRESETS = [
  {
    label: 'เจนสไปรต์ชีตด้วย sprite-gen',
    prompt:
      'ช่วยเตรียมและสร้างสไปรต์ชีตด้วย sprite-gen (prepare -> gen-set --provider antigravity -> extract --decontam auto -> compose-atlas) จาก Master Blueprint ของโปรเจกต์นี้ พร้อมสรุปผลลัพธ์',
  },
  {
    label: 'Auto-Rig + Mesh/IK/Physics ใน OpenBone',
    prompt:
      'ช่วยสร้างโปรเจกต์ OpenBone (.obone) นำเข้าชิ้นส่วนแล้วรัน auto_rig พร้อม Weighted Mesh (trace_mesh + auto_weights), IK และ Physics จากนั้นเรนเดอร์ภาพด้วย render_frame เพื่อตรวจงาน',
  },
  {
    label: 'ทำคอมโบ State Machine + เรนเดอร์ GIF',
    prompt:
      'ช่วยสร้างแอนิเมชันคอมโบและ State Machine ใน OpenBone จากนั้นเรนเดอร์พรีวิวด้วย render_gif และเตรียมส่งออก Godot .tres/.tscn',
  },
];

export function OrchestratorTab() {
  const activeProjectId = useStudioStore((s) => s.activeProjectId);
  const refs = useStudioStore((s) => s.refs);

  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [input, setInput] = useState('');
  const [selectedRefs, setSelectedRefs] = useState<string[]>([]);
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [streaming, setStreaming] = useState(false);
  const [activeJobId, setActiveJobId] = useState<string | null>(null);
  const abortRef = useRef<AbortController | null>(null);

  useEffect(() => {
    abortRef.current?.abort();
    abortRef.current = null;
    setSessionId(null);
    setSelectedRefs([]);
    setMessages([]);
    setStreaming(false);
    setActiveJobId(null);
  }, [activeProjectId]);

  useEffect(() => () => {
    abortRef.current?.abort();
  }, []);

  const toggleRef = (relPath: string) => {
    setSelectedRefs((prev) =>
      prev.includes(relPath) ? prev.filter((p) => p !== relPath) : [...prev, relPath],
    );
  };

  const handleCancel = async () => {
    abortRef.current?.abort();
    if (activeJobId) {
      try {
        await api.cancelJob(activeJobId);
      } catch {
        // ignore if already ended
      }
    }
    setStreaming(false);
    setActiveJobId(null);
  };

  const sendMessage = async (textToSend?: string) => {
    const content = (textToSend ?? input).trim();
    if (!content || !activeProjectId || streaming) return;

    const userMsg: ChatMessage = {
      id: `u-${Date.now()}`,
      role: 'user',
      text: content,
      attachedRefs: [...selectedRefs],
    };
    const assistantId = `a-${Date.now() + 1}`;
    const assistantMsg: ChatMessage = {
      id: assistantId,
      role: 'assistant',
      text: '',
      tools: [],
      artifacts: [],
    };

    setMessages((prev) => [...prev, userMsg, assistantMsg]);
    if (!textToSend) setInput('');
    setStreaming(true);

    const controller = new AbortController();
    abortRef.current = controller;

    const patchAssistant = (updater: (m: ChatMessage) => ChatMessage) => {
      setMessages((prev) => prev.map((m) => (m.id === assistantId ? updater(m) : m)));
    };

    try {
      await postSse({
        url: `/api/projects/${activeProjectId}/orchestrator/chat`,
        body: {
          message: content,
          resume_id: sessionId,
          attached_refs: selectedRefs,
        },
        signal: controller.signal,
        onJobId: (id) => setActiveJobId(id),
        onEvent: ({ event, data }) => {
          if (event === 'session_init') {
            const sid = typeof data.session_id === 'string' ? data.session_id : null;
            if (sid) setSessionId(sid);
          } else if (event === 'assistant_delta') {
            const delta = typeof data.text === 'string' ? data.text : '';
            patchAssistant((m) => ({ ...m, text: m.text + delta }));
          } else if (event === 'tool_status') {
            const item: ToolStatusItem = {
              tool: String(data.tool ?? 'tool'),
              tool_use_id: typeof data.tool_use_id === 'string' ? data.tool_use_id : undefined,
              status:
                data.status === 'error'
                  ? 'error'
                  : data.status === 'completed'
                    ? 'completed'
                    : 'running',
            };
            patchAssistant((m) => {
              const existing = m.tools ?? [];
              const idx = item.tool_use_id
                ? existing.findIndex((t) => t.tool_use_id === item.tool_use_id)
                : -1;
              if (idx >= 0) {
                const next = [...existing];
                const preservedTool =
                  !item.tool || item.tool === 'tool' ? next[idx].tool : item.tool;
                next[idx] = { ...next[idx], ...item, tool: preservedTool };
                return { ...m, tools: next };
              }
              return { ...m, tools: [...existing, item] };
            });
          } else if (event === 'artifact_preview') {
            const artifact: ArtifactPreview = {
              filename: String(data.filename ?? 'preview'),
              rel_path: String(data.rel_path ?? ''),
              url: String(data.url ?? ''),
              kind: data.kind === 'gif' ? 'gif' : 'image',
            };
            if (artifact.url) {
              patchAssistant((m) => ({
                ...m,
                artifacts: [...(m.artifacts ?? []), artifact],
              }));
            }
          } else if (event === 'done') {
            const sid = typeof data.session_id === 'string' ? data.session_id : null;
            if (sid) setSessionId(sid);
          } else if (event === 'error') {
            patchAssistant((m) => ({
              ...m,
              error: String(data.detail ?? 'เกิดข้อผิดพลาดจาก AI Orchestrator'),
            }));
          } else if (event === 'cancelled') {
            patchAssistant((m) => ({
              ...m,
              error: 'ยกเลิกการทำงานแล้ว',
            }));
          }
        },
      });
    } catch (err) {
      if ((err as Error).name !== 'AbortError') {
        patchAssistant((m) => ({
          ...m,
          error: err instanceof Error ? err.message : 'เชื่อมต่อ SSE ไม่สำเร็จ',
        }));
      }
    } finally {
      setStreaming(false);
      setActiveJobId(null);
      abortRef.current = null;
    }
  };

  return (
    <div className="flex h-full flex-col gap-3 p-4">
      <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-zinc-800/80 bg-zinc-900/60 p-3">
        <div>
          <h2 className="text-sm font-semibold text-zinc-100">
            AI คุมระบบ (Orchestrator) — agy Multi-Turn
          </h2>
          <p className="text-xs text-zinc-400">
            สั่งงานภาษาไทยเพื่อคุมทั้ง sprite-gen และ OpenBone MCP พร้อมตรวจภาพอัตโนมัติ
          </p>
        </div>
        <div className="flex items-center gap-2">
          {sessionId && (
            <span className="rounded-md border border-indigo-500/30 bg-indigo-500/10 px-2 py-1 font-mono text-[11px] text-indigo-300">
              Session: {sessionId.slice(0, 8)}
            </span>
          )}
          <button
            type="button"
            onClick={() => {
              setMessages([]);
              setSessionId(null);
            }}
            disabled={streaming}
            className="inline-flex items-center gap-1 rounded-lg border border-zinc-700 bg-zinc-900 px-2.5 py-1.5 text-xs text-zinc-300 transition hover:bg-zinc-800 disabled:opacity-40"
          >
            <RotateCcw className="h-3.5 w-3.5" />
            <span>เริ่มแชตใหม่</span>
          </button>
        </div>
      </div>

      <div className="grid grid-cols-1 gap-2 md:grid-cols-3">
        {WORKFLOW_PRESETS.map((preset) => (
          <button
            key={preset.label}
            type="button"
            disabled={!activeProjectId || streaming}
            onClick={() => void sendMessage(preset.prompt)}
            className="rounded-xl border border-zinc-800 bg-zinc-900/70 px-3 py-2.5 text-left text-xs font-medium text-zinc-200 transition hover:border-indigo-500/60 hover:bg-indigo-500/10 disabled:opacity-45"
          >
            {preset.label}
          </button>
        ))}
      </div>

      <div className="flex-1 space-y-3 overflow-y-auto rounded-xl border border-zinc-800/80 bg-zinc-950/70 p-4">
        {messages.length === 0 ? (
          <div className="flex h-full flex-col items-center justify-center text-center text-zinc-500">
            <Bot className="mb-2 h-9 w-9 text-indigo-400/70" />
            <p className="text-sm font-medium text-zinc-300">
              พร้อมรับคำสั่งภาษาไทยสำหรับโปรเจกต์ 2D ของคุณ
            </p>
            <p className="mt-1 max-w-md text-xs text-zinc-500">
              เลือกปุ่มเวิร์กโฟลว์ด้านบน หรือพิมพ์คำสั่งเองด้านล่างเพื่อสั่งงาน sprite-gen และ OpenBone MCP
            </p>
          </div>
        ) : (
          messages.map((msg) => (
            <div
              key={msg.id}
              className={`rounded-xl border p-3 text-sm ${
                msg.role === 'user'
                  ? 'ml-auto max-w-2xl border-indigo-500/40 bg-indigo-500/15 text-zinc-100'
                  : 'mr-auto max-w-3xl border-zinc-800 bg-zinc-900/80 text-zinc-200'
              }`}
            >
              <div className="mb-1 text-[11px] font-semibold text-zinc-400">
                {msg.role === 'user' ? 'คุณ' : 'Ezy-Rig AI (agy)'}
              </div>
              {msg.text && <p className="whitespace-pre-wrap leading-relaxed">{msg.text}</p>}

              {msg.tools && msg.tools.length > 0 && (
                <div className="mt-2.5 flex flex-wrap gap-1.5">
                  {msg.tools.map((t, idx) => (
                    <span
                      key={`${t.tool}-${idx}`}
                      className="inline-flex items-center gap-1 rounded-md border border-zinc-700 bg-zinc-950 px-2 py-0.5 font-mono text-[11px] text-zinc-300"
                    >
                      {t.status === 'running' && (
                        <Loader2 className="h-3 w-3 animate-spin text-amber-400" />
                      )}
                      {t.status === 'completed' && (
                        <CheckCircle2 className="h-3 w-3 text-emerald-400" />
                      )}
                      {t.status === 'error' && <XCircle className="h-3 w-3 text-rose-400" />}
                      <Wrench className="h-3 w-3 text-zinc-500" />
                      <span>{t.tool}</span>
                    </span>
                  ))}
                </div>
              )}

              {msg.artifacts && msg.artifacts.length > 0 && (
                <div className="mt-3 grid grid-cols-2 gap-2 sm:grid-cols-3">
                  {msg.artifacts.map((art) => (
                    <a
                      key={art.rel_path}
                      href={art.url}
                      target="_blank"
                      rel="noreferrer"
                      className="overflow-hidden rounded-lg border border-zinc-700 bg-zinc-950 transition hover:border-indigo-500"
                    >
                      <img
                        src={art.url}
                        alt={art.filename}
                        className="h-32 w-full object-contain p-1"
                      />
                      <div className="truncate border-t border-zinc-800 px-2 py-1 text-[10px] text-zinc-400">
                        {art.filename}
                      </div>
                    </a>
                  ))}
                </div>
              )}

              {msg.error && (
                <div className="mt-2 rounded-md border border-rose-500/40 bg-rose-500/10 px-2.5 py-1.5 text-xs text-rose-300">
                  {msg.error}
                </div>
              )}
            </div>
          ))
        )}
      </div>

      {refs.length > 0 && (
        <div className="flex flex-wrap items-center gap-1.5 text-xs">
          <span className="inline-flex items-center gap-1 text-zinc-400">
            <Paperclip className="h-3.5 w-3.5" />
            แนบภาพอ้างอิง:
          </span>
          {refs.map((ref) => {
            const active = selectedRefs.includes(ref.rel_path);
            return (
              <button
                key={ref.rel_path}
                type="button"
                onClick={() => toggleRef(ref.rel_path)}
                className={`rounded-full border px-2.5 py-0.5 text-[11px] transition ${
                  active
                    ? 'border-indigo-500 bg-indigo-500/20 text-indigo-200'
                    : 'border-zinc-800 bg-zinc-900 text-zinc-400 hover:text-zinc-200'
                }`}
              >
                {ref.filename}
              </button>
            );
          })}
        </div>
      )}

      <form
        onSubmit={(e) => {
          e.preventDefault();
          void sendMessage();
        }}
        className="flex items-center gap-2"
      >
        <input
          type="text"
          value={input}
          onChange={(e) => setInput(e.target.value)}
          disabled={!activeProjectId || streaming}
          placeholder='สั่งงาน AI ภาษาไทย เช่น "เจนสไปรต์ชีตเดิน 8 เฟรม หรือ Auto-Rig ใน OpenBone"...'
          className="flex-1 rounded-xl border border-zinc-800 bg-zinc-900 px-3.5 py-2.5 text-sm text-zinc-100 placeholder:text-zinc-500 focus:border-indigo-500 focus:outline-none disabled:opacity-50"
        />
        {streaming ? (
          <button
            type="button"
            onClick={() => void handleCancel()}
            className="inline-flex items-center gap-1.5 rounded-xl bg-rose-600 px-4 py-2.5 text-sm font-semibold text-white transition hover:bg-rose-500"
          >
            <Square className="h-4 w-4" />
            <span>หยุด</span>
          </button>
        ) : (
          <button
            type="submit"
            disabled={!activeProjectId || !input.trim()}
            className="inline-flex items-center gap-1.5 rounded-xl bg-indigo-600 px-4 py-2.5 text-sm font-semibold text-white transition hover:bg-indigo-500 disabled:opacity-45"
          >
            <Send className="h-4 w-4" />
            <span>ส่งคำสั่ง</span>
          </button>
        )}
      </form>
    </div>
  );
}
