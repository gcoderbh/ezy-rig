import { useCallback, useEffect, useRef, useState } from 'react';
import {
  Clapperboard,
  Play,
  RefreshCw,
  Square,
  Upload,
  Wand2,
} from 'lucide-react';
import { api, postSse } from '../../lib';
import { useStudioStore } from '../../store';
import type { SpriteForgeClipItem, SpriteForgeResult, SpriteForgeStatus } from '../../types';
import { SpriteForgeResultCard } from './SpriteForgeResultCard';

type ActionKind = 'idle' | 'walk' | 'run' | 'attack' | 'jump' | 'hurt';
type FinishKind = 'hd' | 'pixel' | 'hibit';

const ACTIONS: { id: ActionKind; label: string }[] = [
  { id: 'run', label: 'วิ่ง (run)' },
  { id: 'walk', label: 'เดิน (walk)' },
  { id: 'idle', label: 'ยืนหายใจ (idle)' },
  { id: 'attack', label: 'โจมตี (attack)' },
  { id: 'jump', label: 'กระโดด (jump)' },
  { id: 'hurt', label: 'รับดาเมจ (hurt)' },
];

const FINISHES: { id: FinishKind; label: string; defaultHeight: number }[] = [
  { id: 'hd', label: 'HD คมชัด (256px)', defaultHeight: 256 },
  { id: 'pixel', label: 'Pixel Art (80px)', defaultHeight: 80 },
  { id: 'hibit', label: 'Hibit (80px)', defaultHeight: 80 },
];

function Badge({ ok, label }: { ok: boolean; label: string }) {
  return (
    <span
      className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[11px] font-medium ${
        ok
          ? 'border-emerald-500/40 bg-emerald-500/10 text-emerald-300'
          : 'border-zinc-700 bg-zinc-900 text-zinc-400'
      }`}
    >
      <span className={`h-1.5 w-1.5 rounded-full ${ok ? 'bg-emerald-400' : 'bg-zinc-500'}`} />
      {label}
    </span>
  );
}

export function SpriteForgeTab() {
  const activeProjectId = useStudioStore((s) => s.activeProjectId);

  const [doctor, setDoctor] = useState<SpriteForgeStatus | null>(null);
  const [doctorLoading, setDoctorLoading] = useState(false);
  const [clips, setClips] = useState<SpriteForgeClipItem[]>([]);
  const [selectedClip, setSelectedClip] = useState('');

  const [action, setAction] = useState<ActionKind>('run');
  const [finish, setFinish] = useState<FinishKind>('hd');
  const [targetHeight, setTargetHeight] = useState(256);
  const [fps, setFps] = useState(12);
  const [colourLock, setColourLock] = useState(true);
  const [lockFeet, setLockFeet] = useState(true);
  const [useMasterBlueprint, setUseMasterBlueprint] = useState(true);

  const [uploading, setUploading] = useState(false);
  const [running, setRunning] = useState(false);
  const [stageLabel, setStageLabel] = useState<string | null>(null);
  const [logs, setLogs] = useState<string[]>([]);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [result, setResult] = useState<SpriteForgeResult | null>(null);

  const activeJobIdRef = useRef<string | null>(null);
  const abortRef = useRef<AbortController | null>(null);
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  const fetchDoctor = useCallback(async () => {
    setDoctorLoading(true);
    try {
      const data = await api.getSpriteForgeDoctor();
      setDoctor(data);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'ไม่สามารถตรวจสอบ Sprite Forge Doctor ได้');
    } finally {
      setDoctorLoading(false);
    }
  }, []);

  const fetchClips = useCallback(async (projectId: string) => {
    try {
      const data = await api.listSpriteForgeClips(projectId);
      setClips(data.clips);
      setSelectedClip((prev) =>
        prev && data.clips.some((c) => c.filename === prev)
          ? prev
          : data.clips[0]?.filename ?? '',
      );
    } catch {
      setClips([]);
    }
  }, []);

  useEffect(() => {
    void fetchDoctor();
  }, [fetchDoctor]);

  useEffect(() => {
    setResult(null);
    setLogs([]);
    setErrorMsg(null);
    setStageLabel(null);
    if (activeProjectId) {
      void fetchClips(activeProjectId);
    } else {
      setClips([]);
      setSelectedClip('');
    }
  }, [activeProjectId, fetchClips]);

  const handleFinishChange = (next: FinishKind) => {
    setFinish(next);
    const preset = FINISHES.find((f) => f.id === next);
    if (preset) setTargetHeight(preset.defaultHeight);
    if (next === 'hibit') setColourLock(false);
  };

  const handleUploadClip = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file || !activeProjectId) return;
    setUploading(true);
    setErrorMsg(null);
    try {
      const uploaded = await api.uploadSpriteForgeClip(activeProjectId, file);
      await fetchClips(activeProjectId);
      setSelectedClip(uploaded.filename);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'อัปโหลดวิดีโอไม่สำเร็จ');
    } finally {
      setUploading(false);
      if (fileInputRef.current) fileInputRef.current.value = '';
    }
  };

  const handleCancel = async () => {
    abortRef.current?.abort();
    const jobId = activeJobIdRef.current;
    if (jobId) {
      try {
        await api.cancelJob(jobId);
      } catch {
        // ignore
      }
    }
    setRunning(false);
    setStageLabel('ยกเลิกแล้ว');
  };

  const handleRunPipeline = async () => {
    if (!activeProjectId || !selectedClip || running) return;
    setRunning(true);
    setErrorMsg(null);
    setResult(null);
    setLogs([`เริ่มแปลงวิดีโอ ${selectedClip} → ${action} (${finish.toUpperCase()})...`]);
    setStageLabel('กำลังเริ่มต้น...');

    const controller = new AbortController();
    abortRef.current = controller;

    try {
      await postSse({
        url: `/api/projects/${activeProjectId}/sprite-forge/video-to-sprite/stream`,
        body: {
          clip_filename: selectedClip,
          action,
          finish,
          target_height: targetHeight,
          fps,
          colour_lock: colourLock,
          lock_feet: lockFeet,
          use_master_blueprint: useMasterBlueprint,
        },
        signal: controller.signal,
        onJobId: (id) => {
          activeJobIdRef.current = id;
        },
        onEvent: (evt) => {
          if (evt.event === 'stage') {
            setStageLabel(String(evt.data.label ?? evt.data.stage ?? ''));
          } else if (evt.event === 'log') {
            setLogs((prev) => [...prev.slice(-120), String(evt.data.line ?? '')]);
          } else if (evt.event === 'result') {
            setResult(evt.data as unknown as SpriteForgeResult);
          } else if (evt.event === 'error') {
            setErrorMsg(String(evt.data.message ?? 'เกิดข้อผิดพลาดใน pipeline'));
          } else if (evt.event === 'done') {
            setStageLabel('เสร็จสมบูรณ์');
          } else if (evt.event === 'cancelled') {
            setStageLabel('ยกเลิกแล้ว');
          }
        },
      });
    } catch (err) {
      if ((err as Error).name !== 'AbortError') {
        setErrorMsg(err instanceof Error ? err.message : 'ไม่สามารถรัน Video-to-Sprite ได้');
      }
    } finally {
      setRunning(false);
      activeJobIdRef.current = null;
      abortRef.current = null;
    }
  };

  return (
    <div className="flex h-full flex-col gap-3 overflow-y-auto p-4">
      <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-zinc-800/80 bg-zinc-900/60 px-4 py-3">
        <div>
          <h2 className="flex items-center gap-2 text-sm font-semibold text-zinc-100">
            <Clapperboard className="h-4 w-4 text-indigo-400" />
            <span>วิดีโอเป็นสไปรต์ (agent-sprite-forge / video2dsprite)</span>
          </h2>
          <p className="text-xs text-zinc-400">
            อัปโหลดคลิป .mp4/.webm → Soft Matte → ล็อกเท้า → เลือกลูป/Retime → OKLab Colour Lock → ส่งออก Godot 4
          </p>
        </div>

        <button
          type="button"
          onClick={() => void fetchDoctor()}
          disabled={doctorLoading}
          className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-700 bg-zinc-900 px-3 py-1.5 text-xs font-medium text-zinc-200 hover:bg-zinc-800 disabled:opacity-50"
        >
          <RefreshCw className={`h-3.5 w-3.5 ${doctorLoading ? 'animate-spin' : ''}`} />
          <span>ตรวจ Forge Doctor</span>
        </button>
      </div>

      {/* Live forge_doctor Status Card */}
      <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-zinc-800/80 bg-zinc-900/50 px-4 py-2.5 text-xs">
        <div className="flex flex-wrap items-center gap-2">
          <span className="font-semibold text-zinc-200">Forge Doctor:</span>
          <Badge ok={Boolean(doctor?.available)} label={doctor?.available ? 'พร้อมใช้งาน' : 'ไม่พร้อม'} />
          <Badge ok={Boolean(doctor?.ffmpeg_ok)} label="ffmpeg" />
          <Badge ok={Boolean(doctor?.numpy_ok && doctor?.scipy_ok)} label="numpy + scipy" />
          <Badge ok={Boolean(doctor?.clip_upload_ready)} label="อัปโหลดคลิปพร้อม" />
          <Badge ok={Boolean(doctor?.video_api_routes?.xai)} label="xAI Video" />
          <Badge ok={Boolean(doctor?.video_api_routes?.fal)} label="fal.ai" />
          <Badge ok={Boolean(doctor?.video_api_routes?.byteplus)} label="BytePlus" />
        </div>
        {doctor?.skills_count !== undefined && (
          <span className="text-[11px] text-zinc-400">{doctor.skills_count} skills installed</span>
        )}
      </div>

      {/* Configuration & Upload Card */}
      <div className="grid grid-cols-1 gap-3 lg:grid-cols-12">
        <div className="space-y-3 rounded-xl border border-zinc-800/80 bg-zinc-900/60 p-4 text-xs lg:col-span-5">
          <div className="flex items-center justify-between">
            <h3 className="font-semibold text-zinc-200">1. เลือกหรืออัปโหลดวิดีโอคลิป</h3>
            <button
              type="button"
              disabled={!activeProjectId || uploading || running}
              onClick={() => fileInputRef.current?.click()}
              className="inline-flex items-center gap-1.5 rounded-lg border border-indigo-500/40 bg-indigo-500/15 px-3 py-1.5 font-medium text-indigo-200 hover:bg-indigo-500/25 disabled:opacity-45"
            >
              <Upload className="h-3.5 w-3.5" />
              <span>{uploading ? 'กำลังอัปโหลด...' : 'อัปโหลด .mp4/.webm'}</span>
            </button>
            <input
              ref={fileInputRef}
              type="file"
              accept=".mp4,.mov,.webm,video/mp4,video/webm,video/quicktime"
              onChange={(e) => void handleUploadClip(e)}
              className="hidden"
            />
          </div>

          <select
            value={selectedClip}
            onChange={(e) => setSelectedClip(e.target.value)}
            disabled={clips.length === 0 || running}
            className="w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-2 text-zinc-100"
          >
            {clips.length === 0 ? (
              <option value="">ยังไม่มีคลิปในโปรเจกต์ — กดปุ่มอัปโหลดด้านบน</option>
            ) : (
              clips.map((c) => (
                <option key={c.filename} value={c.filename}>
                  {c.filename} ({Math.max(1, Math.round(c.size_bytes / 1024))} KB)
                </option>
              ))
            )}
          </select>

          <div className="grid grid-cols-2 gap-2.5">
            <label className="space-y-1">
              <span className="text-zinc-400">ท่าทาง (Action)</span>
              <select
                value={action}
                onChange={(e) => setAction(e.target.value as ActionKind)}
                disabled={running}
                className="w-full rounded-lg border border-zinc-700 bg-zinc-950 px-2.5 py-2 text-zinc-100"
              >
                {ACTIONS.map((a) => (
                  <option key={a.id} value={a.id}>
                    {a.label}
                  </option>
                ))}
              </select>
            </label>

            <label className="space-y-1">
              <span className="text-zinc-400">สไตล์ภาพ (Finish)</span>
              <select
                value={finish}
                onChange={(e) => handleFinishChange(e.target.value as FinishKind)}
                disabled={running}
                className="w-full rounded-lg border border-zinc-700 bg-zinc-950 px-2.5 py-2 text-zinc-100"
              >
                {FINISHES.map((f) => (
                  <option key={f.id} value={f.id}>
                    {f.label}
                  </option>
                ))}
              </select>
            </label>

            <label className="space-y-1">
              <span className="text-zinc-400">ความสูงเป้าหมาย (px)</span>
              <input
                type="number"
                min={16}
                max={1024}
                value={targetHeight}
                onChange={(e) => setTargetHeight(Number(e.target.value) || 128)}
                disabled={running}
                className="w-full rounded-lg border border-zinc-700 bg-zinc-950 px-2.5 py-1.5 text-zinc-100"
              />
            </label>

            <label className="space-y-1">
              <span className="text-zinc-400">เฟรมเรต (FPS)</span>
              <input
                type="number"
                min={1}
                max={60}
                value={fps}
                onChange={(e) => setFps(Number(e.target.value) || 12)}
                disabled={running}
                className="w-full rounded-lg border border-zinc-700 bg-zinc-950 px-2.5 py-1.5 text-zinc-100"
              />
            </label>
          </div>

          <div className="flex flex-wrap gap-3 pt-1 text-zinc-300">
            <label className="flex cursor-pointer items-center gap-1.5">
              <input
                type="checkbox"
                checked={colourLock}
                disabled={finish === 'hibit' || running}
                onChange={(e) => setColourLock(e.target.checked)}
                className="accent-indigo-500"
              />
              <span>OKLab Colour Lock</span>
            </label>
            <label className="flex cursor-pointer items-center gap-1.5">
              <input
                type="checkbox"
                checked={lockFeet}
                disabled={running}
                onChange={(e) => setLockFeet(e.target.checked)}
                className="accent-indigo-500"
              />
              <span>ล็อกเท้า (Lock Feet)</span>
            </label>
            <label className="flex cursor-pointer items-center gap-1.5">
              <input
                type="checkbox"
                checked={useMasterBlueprint}
                disabled={running}
                onChange={(e) => setUseMasterBlueprint(e.target.checked)}
                className="accent-indigo-500"
              />
              <span>อ้างอิง Master Blueprint</span>
            </label>
          </div>

          <div className="flex items-center gap-2 pt-1">
            <button
              type="button"
              disabled={!activeProjectId || !selectedClip || running || !doctor?.available}
              onClick={() => void handleRunPipeline()}
              className="inline-flex flex-1 items-center justify-center gap-1.5 rounded-lg bg-indigo-600 px-3 py-2 font-semibold text-white transition hover:bg-indigo-500 disabled:opacity-45"
            >
              {running ? <Wand2 className="h-4 w-4 animate-pulse" /> : <Play className="h-4 w-4" />}
              <span>{running ? 'กำลังแปลงวิดีโอเป็นสไปรต์...' : 'เริ่มแปลงวิดีโอเป็นสไปรต์'}</span>
            </button>
            {running && (
              <button
                type="button"
                onClick={() => void handleCancel()}
                className="inline-flex items-center gap-1 rounded-lg border border-rose-500/40 bg-rose-500/15 px-3 py-2 font-medium text-rose-200 hover:bg-rose-500/25"
              >
                <Square className="h-3.5 w-3.5" />
                <span>ยกเลิก</span>
              </button>
            )}
          </div>

          {errorMsg && (
            <p className="rounded-lg border border-rose-500/40 bg-rose-500/10 px-3 py-2 text-rose-300">
              {errorMsg}
            </p>
          )}
        </div>

        {/* Live SSE Terminal */}
        <div className="flex flex-col rounded-xl border border-zinc-800/80 bg-zinc-950 p-3.5 text-xs lg:col-span-7">
          <div className="mb-2 flex items-center justify-between border-b border-zinc-800 pb-2">
            <span className="font-semibold text-zinc-200">บันทึกการทำงานแบบเรียลไทม์ (SSE)</span>
            <span className="rounded bg-indigo-500/15 px-2 py-0.5 text-[11px] text-indigo-300">
              {stageLabel ?? 'พร้อมทำงาน'}
            </span>
          </div>
          <div className="min-h-[200px] flex-1 overflow-y-auto rounded-lg bg-zinc-900/60 p-2.5 font-mono text-[11px] leading-relaxed text-zinc-300">
            {logs.length === 0 ? (
              <p className="text-zinc-500">
                เลือกคลิปวิดีโอแล้วกด &quot;เริ่มแปลงวิดีโอเป็นสไปรต์&quot; เพื่อรัน Soft Matte → Register → Gait Loop → Finish → Godot 4
              </p>
            ) : (
              logs.map((line, i) => (
                <div key={`${i}-${line.slice(0, 16)}`} className="whitespace-pre-wrap break-all">
                  {line}
                </div>
              ))
            )}
          </div>
        </div>
      </div>

      {result && <SpriteForgeResultCard result={result} />}
    </div>
  );
}
