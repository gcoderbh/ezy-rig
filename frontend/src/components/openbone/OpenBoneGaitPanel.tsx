import { useState } from 'react';
import { Footprints } from 'lucide-react';
import { api } from '../../lib';
import type { OpenBoneGaitResponse } from '../../types';

interface OpenBoneGaitPanelProps {
  projectId: string | null;
  filename: string;
  disabled: boolean;
  onStatus?: (msg: string) => void;
  onError?: (msg: string) => void;
}

export function OpenBoneGaitPanel({
  projectId,
  filename,
  disabled,
  onStatus,
  onError,
}: OpenBoneGaitPanelProps) {
  const [mode, setMode] = useState<'run' | 'walk'>('run');
  const [stride, setStride] = useState(420);
  const [lift, setLift] = useState(92);
  const [torsoLean, setTorsoLean] = useState(18);
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<OpenBoneGaitResponse | null>(null);

  const handleModeChange = (next: 'run' | 'walk') => {
    setMode(next);
    if (next === 'run') {
      setStride(420);
      setLift(92);
      setTorsoLean(18);
    } else {
      setStride(220);
      setLift(38);
      setTorsoLean(7);
    }
  };

  const handleApplyGait = async () => {
    if (!projectId || busy || disabled) return;
    setBusy(true);
    onStatus?.(`กำลังสร้างท่า${mode === 'run' ? 'วิ่งเร็ว (16f)' : 'เดิน (12f)'} Gait IK...`);
    try {
      const res = await api.openBoneApplyGait(projectId, {
        filename,
        mode,
        frames: mode === 'run' ? 16 : 12,
        fps: mode === 'run' ? 16 : 12,
        stride_world_units: stride,
        lift_height: lift,
        torso_lean_deg: torsoLean,
      });
      setResult(res);
      onStatus?.(
        `สร้าง Gait IK (${res.gait_report.animation_name}) สำเร็จ — drift=${res.gait_report.max_foot_drift_px}px, clamps=${res.gait_report.ik_clamps}`,
      );
    } catch (err) {
      onError?.(err instanceof Error ? err.message : 'สร้าง Gait IK ไม่สำเร็จ');
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="rounded-xl border border-indigo-500/30 bg-zinc-900/60 p-3.5 text-xs">
      <div className="mb-2.5 flex items-center justify-between">
        <h3 className="flex items-center gap-1.5 font-semibold text-indigo-200">
          <Footprints className="h-3.5 w-3.5 text-cyan-400" />
          <span>สร้างท่าวิ่ง/เดิน Gait IK (0px Drift)</span>
        </h3>
        {result && (
          <span className="rounded-full border border-emerald-500/40 bg-emerald-500/15 px-2 py-0.5 text-[10px] font-semibold text-emerald-300">
            drift = {result.gait_report.max_foot_drift_px.toFixed(1)}px · clamps ={' '}
            {result.gait_report.ik_clamps}
          </span>
        )}
      </div>

      <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
        <label className="space-y-1">
          <span className="text-[11px] text-zinc-400">โหมด</span>
          <select
            value={mode}
            onChange={(e) => handleModeChange(e.target.value as 'run' | 'walk')}
            disabled={busy}
            className="w-full rounded-lg border border-zinc-700 bg-zinc-950 px-2 py-1.5 text-zinc-100"
          >
            <option value="run">วิ่งเร็ว (Run 16f)</option>
            <option value="walk">เดิน (Walk 12f)</option>
          </select>
        </label>

        <label className="space-y-1">
          <span className="text-[11px] text-zinc-400">Stride (u)</span>
          <input
            type="number"
            min={40}
            max={700}
            value={stride}
            onChange={(e) => setStride(Number(e.target.value) || 240)}
            disabled={busy}
            className="w-full rounded-lg border border-zinc-700 bg-zinc-950 px-2 py-1.5 text-zinc-100"
          />
        </label>

        <label className="space-y-1">
          <span className="text-[11px] text-zinc-400">ยกส้น (Lift)</span>
          <input
            type="number"
            min={10}
            max={180}
            value={lift}
            onChange={(e) => setLift(Number(e.target.value) || 60)}
            disabled={busy}
            className="w-full rounded-lg border border-zinc-700 bg-zinc-950 px-2 py-1.5 text-zinc-100"
          />
        </label>

        <label className="space-y-1">
          <span className="text-[11px] text-zinc-400">โน้มตัว (°)</span>
          <input
            type="number"
            min={0}
            max={35}
            value={torsoLean}
            onChange={(e) => setTorsoLean(Number(e.target.value) || 14)}
            disabled={busy}
            className="w-full rounded-lg border border-zinc-700 bg-zinc-950 px-2 py-1.5 text-zinc-100"
          />
        </label>
      </div>

      <button
        type="button"
        disabled={!projectId || busy || disabled}
        onClick={() => void handleApplyGait()}
        className="mt-2.5 inline-flex w-full items-center justify-center gap-1.5 rounded-lg bg-cyan-600 px-3 py-2 font-semibold text-white transition hover:bg-cyan-500 disabled:opacity-45"
      >
        <Footprints className="h-3.5 w-3.5" />
        <span>
          {busy ? 'กำลังคำนวณ IK & เรนเดอร์ travel.png...' : 'สร้าง Gait IK + ตรวจเท้า (travel.png)'}
        </span>
      </button>

      {result && (
        <div className="mt-3 space-y-2 rounded-lg border border-zinc-800 bg-zinc-950 p-2">
          <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
            <div>
              <p className="mb-1 text-[10px] text-zinc-400">พรีวิว GIF ({result.gait_report.fps} FPS)</p>
              <img
                src={result.gif_url}
                alt="Gait GIF preview"
                className="max-h-36 w-full rounded object-contain"
              />
            </div>
            <div>
              <p className="mb-1 text-[10px] text-zinc-400">
                ตรวจการวางเท้า (travel.png · stride {result.gait_report.stride_world_units}u)
              </p>
              <img
                src={result.travel_url}
                alt="Zero-drift travel verification"
                className="max-h-36 w-full rounded object-contain"
              />
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
