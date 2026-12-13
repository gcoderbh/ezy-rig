import { useEffect, useRef, useState } from 'react';
import {
  Bone,
  Download,
  ExternalLink,
  Eye,
  EyeOff,
  FilePlus2,
  Film,
  Image as ImageIcon,
  Upload,
} from 'lucide-react';
import { api } from '../../lib';
import { useStudioStore } from '../../store';
import type { GodotExportResponse, OpenBoneRenderResponse } from '../../types';
import { OpenBoneGaitPanel } from './OpenBoneGaitPanel';

export function OpenBoneTab() {
  const activeProjectId = useStudioStore((s) => s.activeProjectId);
  const engines = useStudioStore((s) => s.engines);
  const editorUrl = engines?.openbone_editor.url ?? 'http://127.0.0.1:5174';

  const [showEditor, setShowEditor] = useState(true);
  const [filename, setFilename] = useState('character.obone');
  const [enableMesh, setEnableMesh] = useState(true);
  const [enableIk, setEnableIk] = useState(true);
  const [enablePhysics, setEnablePhysics] = useState(true);
  const [keyColor, setKeyColor] = useState(false);
  const [trim, setTrim] = useState(true);
  const [exportMode, setExportMode] = useState<'spritesheet' | 'obone' | 'obonb'>('spritesheet');

  const [busyAction, setBusyAction] = useState<string | null>(null);
  const [statusMsg, setStatusMsg] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [renderPreview, setRenderPreview] = useState<OpenBoneRenderResponse | null>(null);
  const [exportResult, setExportResult] = useState<GodotExportResponse | null>(null);
  const partsInputRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    setRenderPreview(null);
    setExportResult(null);
    setStatusMsg(null);
    setErrorMsg(null);
    setBusyAction(null);
  }, [activeProjectId]);

  const runAction = async (label: string, fn: () => Promise<void>) => {
    if (!activeProjectId || busyAction) return;
    setBusyAction(label);
    setErrorMsg(null);
    setStatusMsg(`กำลังทำรายการ: ${label}...`);
    try {
      await fn();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : `${label} ไม่สำเร็จ`);
    } finally {
      setBusyAction(null);
    }
  };

  const handleNewProject = () =>
    void runAction('สร้างไฟล์ .obone', async () => {
      if (!activeProjectId) return;
      const res = await api.openBoneNew(activeProjectId, { filename, overwrite: true });
      setStatusMsg(`สร้าง ${res.rel_path} เรียบร้อยแล้ว`);
    });

  const handleImportParts = (e: React.ChangeEvent<HTMLInputElement>) => {
    const files = Array.from(e.target.files ?? []);
    if (files.length === 0 || !activeProjectId) return;
    void runAction('นำเข้าชิ้นส่วนตัวละคร', async () => {
      const res = await api.openBoneImportParts(activeProjectId, files, {
        filename,
        key_color: keyColor,
        trim,
        attach_to_root: true,
      });
      setStatusMsg(`นำเข้า ${res.parts.length} ชิ้นส่วนลง ${res.obone_rel_path} แล้ว`);
      if (partsInputRef.current) partsInputRef.current.value = '';
    });
  };

  const handleAutoRig = () =>
    void runAction('Auto-Rig + Mesh/IK/Physics', async () => {
      if (!activeProjectId) return;
      const res = await api.openBoneAutoRig(activeProjectId, {
        filename,
        ik: enableIk,
        trace_mesh: enableMesh,
        auto_weights: enableMesh,
        physics: enablePhysics,
      });
      setStatusMsg(`Auto-Rig สำเร็จ (${res.steps.join(' → ')})`);
    });

  const handleRender = (mode: 'frame' | 'gif') =>
    void runAction(mode === 'frame' ? 'เรนเดอร์เฟรม' : 'เรนเดอร์ GIF', async () => {
      if (!activeProjectId) return;
      const res = await api.openBoneRender(activeProjectId, {
        mode,
        filename,
        duration: 2.0,
        fps: 20,
        show_bones: mode === 'frame',
      });
      setRenderPreview(res);
      setStatusMsg(`เรนเดอร์ ${res.rel_path} สำเร็จ`);
    });

  const handleExport = () =>
    void runAction('ส่งออก Godot 4', async () => {
      if (!activeProjectId) return;
      const res = await api.openBoneExportGodot(activeProjectId, {
        mode: exportMode,
        filename,
        fps: 30,
        transparent: true,
      });
      setExportResult(res);
      setStatusMsg(`ส่งออก ${res.rel_path ?? exportMode} สำเร็จ`);
    });

  return (
    <div className="flex h-full flex-col gap-3 overflow-y-auto p-4">
      <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-zinc-800/80 bg-zinc-900/60 px-3.5 py-2.5">
        <div>
          <h2 className="text-sm font-semibold text-zinc-100">
            ริก 2D โปร (OpenBone) — Web Editor &amp; MCP Power Panel
          </h2>
          <p className="text-xs text-zinc-400">
            ใช้ OpenBone Web Editor คู่กับคำสั่งลัด MCP: Auto-Rig, Weighted Mesh, IK, Physics และ Godot 4
          </p>
        </div>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => setShowEditor((v) => !v)}
            className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-700 bg-zinc-900 px-3 py-1.5 text-xs font-medium text-zinc-200 transition hover:bg-zinc-800"
          >
            {showEditor ? <EyeOff className="h-3.5 w-3.5" /> : <Eye className="h-3.5 w-3.5" />}
            <span>{showEditor ? 'ซ่อน OpenBone Editor' : 'แสดง OpenBone Editor'}</span>
          </button>
          <a
            href={editorUrl}
            target="_blank"
            rel="noreferrer"
            className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-medium text-white transition hover:bg-indigo-500"
          >
            <span>เปิดแท็บใหม่</span>
            <ExternalLink className="h-3.5 w-3.5" />
          </a>
        </div>
      </div>

      <div className="grid flex-1 grid-cols-1 gap-4 lg:grid-cols-12">
        <div
          className={`space-y-3 ${showEditor ? 'lg:col-span-5' : 'lg:col-span-12'}`}
        >
          <div className="rounded-xl border border-zinc-800/80 bg-zinc-900/60 p-3.5 text-xs">
            <h3 className="mb-2.5 font-semibold text-zinc-200">1. โปรเจกต์ .obone และชิ้นส่วน</h3>
            <div className="flex items-center gap-2">
              <input
                value={filename}
                onChange={(e) => setFilename(e.target.value)}
                className="flex-1 rounded-lg border border-zinc-700 bg-zinc-950 px-2.5 py-1.5 font-mono text-zinc-100"
              />
              <button
                type="button"
                disabled={!activeProjectId || Boolean(busyAction)}
                onClick={handleNewProject}
                className="inline-flex items-center gap-1.5 rounded-lg bg-zinc-800 px-3 py-1.5 font-medium text-zinc-100 hover:bg-zinc-700 disabled:opacity-45"
              >
                <FilePlus2 className="h-3.5 w-3.5 text-indigo-400" />
                <span>สร้าง .obone</span>
              </button>
            </div>

            <div className="mt-2.5 flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-3 text-zinc-300">
                <label className="flex cursor-pointer items-center gap-1.5">
                  <input
                    type="checkbox"
                    checked={keyColor}
                    onChange={(e) => setKeyColor(e.target.checked)}
                    className="accent-indigo-500"
                  />
                  <span>เจาะพื้นหลัง (keyColor)</span>
                </label>
                <label className="flex cursor-pointer items-center gap-1.5">
                  <input
                    type="checkbox"
                    checked={trim}
                    onChange={(e) => setTrim(e.target.checked)}
                    className="accent-indigo-500"
                  />
                  <span>Trim ขอบใส</span>
                </label>
              </div>

              <button
                type="button"
                disabled={!activeProjectId || Boolean(busyAction)}
                onClick={() => partsInputRef.current?.click()}
                className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-700 bg-zinc-900 px-3 py-1.5 font-medium text-zinc-200 hover:bg-zinc-800 disabled:opacity-45"
              >
                <Upload className="h-3.5 w-3.5" />
                <span>อัปโหลดชิ้นส่วน PNG</span>
              </button>
              <input
                ref={partsInputRef}
                type="file"
                multiple
                accept="image/png,image/jpeg,image/webp"
                onChange={handleImportParts}
                className="hidden"
              />
            </div>
          </div>

          <div className="rounded-xl border border-zinc-800/80 bg-zinc-900/60 p-3.5 text-xs">
            <h3 className="mb-2.5 font-semibold text-zinc-200">
              2. Auto-Rig, Weighted Mesh, IK &amp; Physics
            </h3>
            <div className="mb-3 flex flex-wrap gap-3 text-zinc-300">
              <label className="flex cursor-pointer items-center gap-1.5">
                <input
                  type="checkbox"
                  checked={enableMesh}
                  onChange={(e) => setEnableMesh(e.target.checked)}
                  className="accent-indigo-500"
                />
                <span>Weighted Mesh (trace + weights)</span>
              </label>
              <label className="flex cursor-pointer items-center gap-1.5">
                <input
                  type="checkbox"
                  checked={enableIk}
                  onChange={(e) => setEnableIk(e.target.checked)}
                  className="accent-indigo-500"
                />
                <span>IK Constraints</span>
              </label>
              <label className="flex cursor-pointer items-center gap-1.5">
                <input
                  type="checkbox"
                  checked={enablePhysics}
                  onChange={(e) => setEnablePhysics(e.target.checked)}
                  className="accent-indigo-500"
                />
                <span>Physics (ผม/ผ้าคลุม)</span>
              </label>
            </div>
            <button
              type="button"
              disabled={!activeProjectId || Boolean(busyAction)}
              onClick={handleAutoRig}
              className="inline-flex w-full items-center justify-center gap-1.5 rounded-lg bg-indigo-600 px-3 py-2 font-semibold text-white transition hover:bg-indigo-500 disabled:opacity-45"
            >
              <Bone className="h-4 w-4" />
              <span>รัน Auto-Rig ครบชุด</span>
            </button>
          </div>

          <OpenBoneGaitPanel
            projectId={activeProjectId}
            filename={filename}
            disabled={Boolean(busyAction)}
            onStatus={(msg) => {
              setErrorMsg(null);
              setStatusMsg(msg);
            }}
            onError={(msg) => setErrorMsg(msg)}
          />

          <div className="rounded-xl border border-zinc-800/80 bg-zinc-900/60 p-3.5 text-xs">
            <h3 className="mb-2.5 font-semibold text-zinc-200">
              3. ตรวจพรีวิว &amp; ส่งออก Godot 4
            </h3>
            <div className="grid grid-cols-2 gap-2">
              <button
                type="button"
                disabled={!activeProjectId || Boolean(busyAction)}
                onClick={() => handleRender('frame')}
                className="inline-flex items-center justify-center gap-1.5 rounded-lg bg-zinc-800 px-3 py-2 font-medium text-zinc-100 hover:bg-zinc-700 disabled:opacity-45"
              >
                <ImageIcon className="h-3.5 w-3.5 text-sky-400" />
                <span>เรนเดอร์เฟรม</span>
              </button>
              <button
                type="button"
                disabled={!activeProjectId || Boolean(busyAction)}
                onClick={() => handleRender('gif')}
                className="inline-flex items-center justify-center gap-1.5 rounded-lg bg-zinc-800 px-3 py-2 font-medium text-zinc-100 hover:bg-zinc-700 disabled:opacity-45"
              >
                <Film className="h-3.5 w-3.5 text-amber-400" />
                <span>เรนเดอร์ GIF</span>
              </button>
            </div>

            <div className="mt-2.5 flex items-center gap-2">
              <select
                value={exportMode}
                onChange={(e) => setExportMode(e.target.value as 'spritesheet' | 'obone' | 'obonb')}
                className="rounded-lg border border-zinc-700 bg-zinc-950 px-2.5 py-2 text-zinc-200"
              >
                <option value="spritesheet">Godot 4 .tres/.tscn ZIP</option>
                <option value="obone">.obone (embed)</option>
                <option value="obonb">.obonb (binary)</option>
              </select>
              <button
                type="button"
                disabled={!activeProjectId || Boolean(busyAction)}
                onClick={handleExport}
                className="inline-flex flex-1 items-center justify-center gap-1.5 rounded-lg bg-emerald-600 px-3 py-2 font-semibold text-white transition hover:bg-emerald-500 disabled:opacity-45"
              >
                <Download className="h-3.5 w-3.5" />
                <span>ส่งออก Godot 4</span>
              </button>
            </div>

            {renderPreview && (
              <div className="mt-3 overflow-hidden rounded-lg border border-zinc-800 bg-zinc-950 p-2">
                <img
                  src={renderPreview.preview_url}
                  alt={renderPreview.rel_path}
                  className="max-h-48 w-full object-contain"
                />
              </div>
            )}

            {exportResult && (
              <a
                href={exportResult.download_url}
                download
                className="mt-2.5 block rounded-lg border border-emerald-500/40 bg-emerald-500/10 px-3 py-2 text-emerald-300 hover:bg-emerald-500/20"
              >
                ดาวน์โหลดไฟล์ส่งออก ({exportResult.rel_path ?? exportMode})
              </a>
            )}

            {statusMsg && <p className="mt-2 text-[11px] text-zinc-400">{statusMsg}</p>}
            {errorMsg && (
              <p className="mt-2 rounded-md border border-rose-500/40 bg-rose-500/10 px-2.5 py-1.5 text-[11px] text-rose-300">
                {errorMsg}
              </p>
            )}
          </div>
        </div>

        {showEditor && (
          <div className="flex min-h-[480px] flex-col overflow-hidden rounded-xl border border-zinc-800 bg-zinc-950 lg:col-span-7">
            <div className="flex items-center justify-between border-b border-zinc-800 px-3 py-2 text-xs text-zinc-400">
              <span>OpenBone Web Editor ({editorUrl})</span>
              <span className="text-[11px] text-zinc-500">
                {engines?.openbone_editor.available
                  ? 'เชื่อมต่อพร้อมใช้งาน'
                  : 'รัน ./scripts/dev.sh เพื่อเปิด Editor'}
              </span>
            </div>
            <iframe
              title="OpenBone Web Editor"
              src={editorUrl}
              className="h-full min-h-[440px] w-full flex-1 border-0 bg-zinc-950"
            />
          </div>
        )}
      </div>
    </div>
  );
}
