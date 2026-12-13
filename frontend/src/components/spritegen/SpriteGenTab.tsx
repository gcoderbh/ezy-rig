import { useCallback, useEffect, useRef, useState } from 'react';
import {
  Download,
  ExternalLink,
  Layers,
  Play,
  Scissors,
  Sparkles,
  Square,
  Wrench,
} from 'lucide-react';
import { api, postSse } from '../../lib';
import { useStudioStore } from '../../store';
import type {
  CurationStatus,
  GodotExportResponse,
  SpriteGenFramesResponse,
  SpriteGenRunSummary,
} from '../../types';
import { SpriteGenGallery } from './SpriteGenGallery';

export function SpriteGenTab() {
  const activeProjectId = useStudioStore((s) => s.activeProjectId);
  const projects = useStudioStore((s) => s.projects);
  const activeProject = projects.find((p) => p.id === activeProjectId) ?? null;

  const [runName, setRunName] = useState('run-01');
  const [characterId, setCharacterId] = useState('hero');
  const [cellSize, setCellSize] = useState(64);
  const [description, setDescription] = useState('');
  const [pixelUnfake, setPixelUnfake] = useState(true);
  const [decontam, setDecontam] = useState<'auto' | 'palette' | 'off'>('auto');
  const [segmentation, setSegmentation] = useState<'components' | 'projection'>('components');
  const [resMount, setResMount] = useState('res://assets/sprites');

  const [running, setRunning] = useState(false);
  const [jobId, setJobId] = useState<string | null>(null);
  const [logs, setLogs] = useState<string[]>([]);
  const [runs, setRuns] = useState<SpriteGenRunSummary[]>([]);
  const [framesData, setFramesData] = useState<SpriteGenFramesResponse | null>(null);
  const [curation, setCuration] = useState<CurationStatus>({ running: false, url: null, port: null });
  const [godotExport, setGodotExport] = useState<GodotExportResponse | null>(null);
  const [statusMsg, setStatusMsg] = useState<string | null>(null);
  const abortRef = useRef<AbortController | null>(null);

  useEffect(() => {
    abortRef.current?.abort();
    abortRef.current = null;
    setRunning(false);
    setJobId(null);
    setFramesData(null);
    setGodotExport(null);
    setLogs([]);
    setRuns([]);
    setCuration({ running: false, url: null, port: null });
    setStatusMsg(null);
  }, [activeProjectId]);

  useEffect(() => () => {
    abortRef.current?.abort();
  }, []);

  useEffect(() => {
    if (activeProject) {
      setPixelUnfake(activeProject.style === 'pixel_art');
      setCharacterId(activeProject.id.replace(/[^a-zA-Z0-9_-]/g, '_'));
    }
  }, [activeProject]);

  const refreshRuns = useCallback(async () => {
    if (!activeProjectId) return;
    try {
      const [runsRes, curRes] = await Promise.all([
        api.listSpriteGenRuns(activeProjectId),
        api.getCurationStatus(activeProjectId),
      ]);
      setRuns(runsRes.runs);
      setCuration(curRes);
    } catch {
      // ignore initial empty state
    }
  }, [activeProjectId]);

  const loadFrames = useCallback(
    async (targetRun: string) => {
      if (!activeProjectId || !targetRun) return;
      try {
        const res = await api.listSpriteGenFrames(activeProjectId, targetRun);
        setFramesData(res);
      } catch {
        setFramesData(null);
      }
    },
    [activeProjectId],
  );

  useEffect(() => {
    void refreshRuns();
  }, [refreshRuns]);

  const runSseStep = async (endpoint: string, body: Record<string, unknown>, label: string) => {
    if (!activeProjectId || running) return;
    setRunning(true);
    setStatusMsg(`กำลังรัน ${label}...`);
    setLogs((prev) => [...prev, `>>> เริ่มขั้นตอน: ${label}`]);
    const controller = new AbortController();
    abortRef.current = controller;

    try {
      await postSse({
        url: `/api/projects/${activeProjectId}/spritegen/${endpoint}`,
        body,
        signal: controller.signal,
        onJobId: (id) => setJobId(id),
        onEvent: ({ event, data }) => {
          if (event === 'log' && typeof data.line === 'string') {
            setLogs((prev) => [...prev.slice(-300), data.line as string]);
          } else if (event === 'done') {
            setLogs((prev) => [...prev, `✓ ${label} เสร็จสมบูรณ์`]);
            setStatusMsg(`${label} เสร็จสมบูรณ์`);
          } else if (event === 'error') {
            const detail = String(data.detail ?? 'เกิดข้อผิดพลาด');
            setLogs((prev) => [...prev, `✗ ${detail}`]);
            setStatusMsg(detail);
          } else if (event === 'cancelled') {
            setLogs((prev) => [...prev, '⏹ ยกเลิกงานแล้ว']);
            setStatusMsg('ยกเลิกงานแล้ว');
          }
        },
      });
      await refreshRuns();
      await loadFrames(runName);
    } catch (err) {
      if ((err as Error).name !== 'AbortError') {
        const msg = err instanceof Error ? err.message : 'เชื่อมต่อไม่สำเร็จ';
        setLogs((prev) => [...prev, `✗ ${msg}`]);
        setStatusMsg(msg);
      }
    } finally {
      setRunning(false);
      setJobId(null);
      abortRef.current = null;
    }
  };

  const handleCancel = async () => {
    abortRef.current?.abort();
    if (jobId) {
      try {
        await api.cancelJob(jobId);
      } catch {
        // ignore
      }
    }
    setRunning(false);
    setJobId(null);
  };

  const handleToggleCuration = async () => {
    if (!activeProjectId) return;
    try {
      if (curation.running) {
        const res = await api.stopCuration(activeProjectId);
        setCuration(res);
      } else {
        const res = await api.startCuration(activeProjectId, runName);
        setCuration(res);
      }
    } catch (err) {
      setStatusMsg(err instanceof Error ? err.message : 'เปิด Curation Webview ไม่สำเร็จ');
    }
  };

  const handleExportGodot = async () => {
    if (!activeProjectId) return;
    setStatusMsg('กำลังสร้างแพ็กเกจ Godot 4 .tres/.tscn...');
    try {
      const res = await api.exportSpriteGenGodot(activeProjectId, {
        run_name: runName,
        character_id: characterId,
        res_mount: resMount,
      });
      setGodotExport(res);
      setStatusMsg('ส่งออกแพ็กเกจ Godot 4 .tres/.tscn สำเร็จ');
    } catch (err) {
      setStatusMsg(err instanceof Error ? err.message : 'ส่งออก Godot 4 ไม่สำเร็จ');
    }
  };

  return (
    <div className="grid h-full grid-cols-1 gap-4 overflow-y-auto p-4 lg:grid-cols-12">
      <div className="space-y-3 lg:col-span-5">
        <div className="rounded-xl border border-zinc-800/80 bg-zinc-900/60 p-3.5">
          <div className="mb-3 flex items-center justify-between">
            <h2 className="text-sm font-semibold text-zinc-100">ขั้นตอน sprite-gen Pipeline</h2>
            {running && (
              <button
                type="button"
                onClick={() => void handleCancel()}
                className="inline-flex items-center gap-1 rounded-md bg-rose-600 px-2.5 py-1 text-xs font-medium text-white hover:bg-rose-500"
              >
                <Square className="h-3 w-3" />
                <span>หยุดงาน</span>
              </button>
            )}
          </div>

          <div className="grid grid-cols-2 gap-2 text-xs">
            <label className="space-y-1">
              <span className="text-zinc-400">ชื่อรอบ (Run Name)</span>
              <input
                value={runName}
                onChange={(e) => setRunName(e.target.value)}
                className="w-full rounded-lg border border-zinc-700 bg-zinc-950 px-2.5 py-1.5 text-zinc-100 focus:border-indigo-500 focus:outline-none"
              />
            </label>
            <label className="space-y-1">
              <span className="text-zinc-400">Character ID</span>
              <input
                value={characterId}
                onChange={(e) => setCharacterId(e.target.value)}
                className="w-full rounded-lg border border-zinc-700 bg-zinc-950 px-2.5 py-1.5 text-zinc-100 focus:border-indigo-500 focus:outline-none"
              />
            </label>
            <label className="space-y-1">
              <span className="text-zinc-400">ขนาดช่อง (Cell Size)</span>
              <input
                type="number"
                value={cellSize}
                onChange={(e) => setCellSize(Number(e.target.value) || 64)}
                className="w-full rounded-lg border border-zinc-700 bg-zinc-950 px-2.5 py-1.5 text-zinc-100 focus:border-indigo-500 focus:outline-none"
              />
            </label>
            <label className="space-y-1">
              <span className="text-zinc-400">Decontam</span>
              <select
                value={decontam}
                onChange={(e) => setDecontam(e.target.value as 'auto' | 'palette' | 'off')}
                className="w-full rounded-lg border border-zinc-700 bg-zinc-950 px-2.5 py-1.5 text-zinc-100 focus:border-indigo-500 focus:outline-none"
              >
                <option value="auto">auto (แนะนำ)</option>
                <option value="palette">palette</option>
                <option value="off">off</option>
              </select>
            </label>
          </div>

          <div className="mt-2.5 space-y-2 text-xs">
            <input
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              placeholder="คำอธิบายตัวละคร (ไม่บังคับ)"
              className="w-full rounded-lg border border-zinc-700 bg-zinc-950 px-2.5 py-1.5 text-zinc-100 placeholder:text-zinc-500 focus:border-indigo-500 focus:outline-none"
            />
            <div className="flex flex-wrap items-center justify-between gap-2">
              <label className="flex cursor-pointer items-center gap-2 text-zinc-300">
                <input
                  type="checkbox"
                  checked={pixelUnfake}
                  onChange={(e) => setPixelUnfake(e.target.checked)}
                  className="accent-indigo-500"
                />
                <span>เปิด pixel_unfake (คมชัดสำหรับ Pixel Art)</span>
              </label>
              <select
                value={segmentation}
                onChange={(e) => setSegmentation(e.target.value as 'components' | 'projection')}
                className="rounded-md border border-zinc-700 bg-zinc-950 px-2 py-1 text-[11px] text-zinc-300"
              >
                <option value="components">Segmentation: components</option>
                <option value="projection">Segmentation: projection</option>
              </select>
            </div>
          </div>

          <div className="mt-3 grid grid-cols-2 gap-2">
            <button
              type="button"
              disabled={!activeProjectId || running}
              onClick={() =>
                void runSseStep(
                  'prepare',
                  {
                    run_name: runName,
                    character_id: characterId,
                    cell_size: cellSize,
                    description: description || undefined,
                    fit_pixel_unfake: pixelUnfake,
                    force: true,
                  },
                  '1. Prepare',
                )
              }
              className="inline-flex items-center justify-center gap-1.5 rounded-lg bg-zinc-800 px-3 py-2 text-xs font-medium text-zinc-100 transition hover:bg-zinc-700 disabled:opacity-45"
            >
              <Wrench className="h-3.5 w-3.5 text-indigo-400" />
              <span>1. Prepare</span>
            </button>
            <button
              type="button"
              disabled={!activeProjectId || running}
              onClick={() =>
                void runSseStep(
                  'gen',
                  { mode: 'gen-set', run_name: runName, provider: 'antigravity' },
                  '2. Gen-Set (agy)',
                )
              }
              className="inline-flex items-center justify-center gap-1.5 rounded-lg bg-indigo-600 px-3 py-2 text-xs font-medium text-white transition hover:bg-indigo-500 disabled:opacity-45"
            >
              <Sparkles className="h-3.5 w-3.5" />
              <span>2. Gen-Set (agy)</span>
            </button>
            <button
              type="button"
              disabled={!activeProjectId || running}
              onClick={() =>
                void runSseStep(
                  'extract',
                  { run_name: runName, decontam, segmentation },
                  '3. Extract RGBA',
                )
              }
              className="inline-flex items-center justify-center gap-1.5 rounded-lg bg-zinc-800 px-3 py-2 text-xs font-medium text-zinc-100 transition hover:bg-zinc-700 disabled:opacity-45"
            >
              <Scissors className="h-3.5 w-3.5 text-emerald-400" />
              <span>3. Extract RGBA</span>
            </button>
            <button
              type="button"
              disabled={!activeProjectId || running}
              onClick={() =>
                void runSseStep('compose-atlas', { run_name: runName }, '4. Compose Atlas')
              }
              className="inline-flex items-center justify-center gap-1.5 rounded-lg bg-zinc-800 px-3 py-2 text-xs font-medium text-zinc-100 transition hover:bg-zinc-700 disabled:opacity-45"
            >
              <Layers className="h-3.5 w-3.5 text-amber-400" />
              <span>4. Compose Atlas</span>
            </button>
          </div>
        </div>

        <div className="rounded-xl border border-zinc-800/80 bg-zinc-900/60 p-3.5">
          <h3 className="mb-2 text-xs font-semibold text-zinc-200">
            Curation Webview &amp; ส่งออก Godot 4
          </h3>
          <div className="space-y-2.5 text-xs">
            <div className="flex items-center gap-2">
              <button
                type="button"
                disabled={!activeProjectId}
                onClick={() => void handleToggleCuration()}
                className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 font-medium transition disabled:opacity-45 ${
                  curation.running
                    ? 'bg-rose-600 text-white hover:bg-rose-500'
                    : 'border border-zinc-700 bg-zinc-800 text-zinc-100 hover:bg-zinc-700'
                }`}
              >
                <Play className="h-3.5 w-3.5" />
                <span>{curation.running ? 'ปิด Curation Webview' : 'เปิด Curation Webview'}</span>
              </button>
              {curation.running && curation.url && (
                <a
                  href={curation.url}
                  target="_blank"
                  rel="noreferrer"
                  className="inline-flex items-center gap-1 text-indigo-300 underline hover:text-indigo-200"
                >
                  <span>เปิดหน้าต่างคัดเฟรม</span>
                  <ExternalLink className="h-3 w-3" />
                </a>
              )}
            </div>

            <div className="flex items-center gap-2">
              <input
                value={resMount}
                onChange={(e) => setResMount(e.target.value)}
                className="flex-1 rounded-lg border border-zinc-700 bg-zinc-950 px-2.5 py-1.5 font-mono text-[11px] text-zinc-200"
                placeholder="res://assets/sprites"
              />
              <button
                type="button"
                disabled={!activeProjectId}
                onClick={() => void handleExportGodot()}
                className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3 py-1.5 font-semibold text-white transition hover:bg-emerald-500 disabled:opacity-45"
              >
                <Download className="h-3.5 w-3.5" />
                <span>ส่งออก Godot 4 (.tres/.tscn)</span>
              </button>
            </div>

            {godotExport && (
              <a
                href={godotExport.download_url}
                download
                className="block rounded-lg border border-emerald-500/40 bg-emerald-500/10 px-3 py-2 text-emerald-300 hover:bg-emerald-500/20"
              >
                ดาวน์โหลดแพ็กเกจ Godot 4 ZIP พร้อม .tres / .tscn
              </a>
            )}
            {statusMsg && <p className="text-[11px] text-zinc-400">{statusMsg}</p>}
          </div>
        </div>
      </div>

      <SpriteGenGallery
        runs={runs}
        runName={runName}
        framesData={framesData}
        logs={logs}
        onSelectRun={(name) => {
          setRunName(name);
          void loadFrames(name);
        }}
        onRefresh={() => {
          void refreshRuns();
          void loadFrames(runName);
        }}
      />
    </div>
  );
}
