import { useRef, useState } from 'react';
import { FolderPlus, ImagePlus, Star, Trash2, X } from 'lucide-react';
import { useStudioStore } from '../../store';
import type { ProjectStyle } from '../../types';

export function ProjectSidebar() {
  const projects = useStudioStore((s) => s.projects);
  const activeProjectId = useStudioStore((s) => s.activeProjectId);
  const refs = useStudioStore((s) => s.refs);
  const selectProject = useStudioStore((s) => s.selectProject);
  const createProject = useStudioStore((s) => s.createProject);
  const deleteProject = useStudioStore((s) => s.deleteProject);
  const uploadRef = useStudioStore((s) => s.uploadRef);
  const deleteRef = useStudioStore((s) => s.deleteRef);

  const [showCreate, setShowCreate] = useState(false);
  const [name, setName] = useState('');
  const [style, setStyle] = useState<ProjectStyle>('pixel_art');
  const [asBlueprint, setAsBlueprint] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  const handleCreate = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!name.trim()) return;
    setBusy(true);
    setError(null);
    try {
      await createProject(name.trim(), style);
      setName('');
      setShowCreate(false);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'สร้างโปรเจกต์ไม่สำเร็จ');
    } finally {
      setBusy(false);
    }
  };

  const handleFileChange = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    setBusy(true);
    setError(null);
    try {
      await uploadRef(file, asBlueprint);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'อัปโหลดภาพไม่สำเร็จ');
    } finally {
      setBusy(false);
      if (fileInputRef.current) fileInputRef.current.value = '';
    }
  };

  return (
    <aside className="flex w-72 shrink-0 flex-col border-r border-zinc-800/80 bg-zinc-950/80">
      <div className="border-b border-zinc-800/80 p-3">
        <div className="mb-2 flex items-center justify-between">
          <h2 className="text-xs font-semibold tracking-wider text-zinc-400 uppercase">
            โปรเจกต์ ({projects.length})
          </h2>
          <button
            type="button"
            onClick={() => setShowCreate((v) => !v)}
            className="inline-flex items-center gap-1 rounded-md bg-indigo-600 px-2 py-1 text-xs font-medium text-white transition hover:bg-indigo-500"
          >
            {showCreate ? <X className="h-3.5 w-3.5" /> : <FolderPlus className="h-3.5 w-3.5" />}
            <span>{showCreate ? 'ปิด' : 'สร้างใหม่'}</span>
          </button>
        </div>

        {showCreate && (
          <form
            onSubmit={(e) => void handleCreate(e)}
            className="mb-3 space-y-2 rounded-lg border border-zinc-800 bg-zinc-900/90 p-2.5"
          >
            <input
              type="text"
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="ชื่อโปรเจกต์ เช่น Knight Hero"
              className="w-full rounded-md border border-zinc-700 bg-zinc-950 px-2.5 py-1.5 text-xs text-zinc-100 placeholder:text-zinc-500 focus:border-indigo-500 focus:outline-none"
            />
            <div className="grid grid-cols-2 gap-1.5">
              <button
                type="button"
                onClick={() => setStyle('pixel_art')}
                className={`rounded-md border px-2 py-1 text-xs font-medium transition ${
                  style === 'pixel_art'
                    ? 'border-indigo-500 bg-indigo-500/20 text-indigo-200'
                    : 'border-zinc-700 bg-zinc-950 text-zinc-400 hover:text-zinc-200'
                }`}
              >
                Pixel Art
              </button>
              <button
                type="button"
                onClick={() => setStyle('ghibli_2d')}
                className={`rounded-md border px-2 py-1 text-xs font-medium transition ${
                  style === 'ghibli_2d'
                    ? 'border-indigo-500 bg-indigo-500/20 text-indigo-200'
                    : 'border-zinc-700 bg-zinc-950 text-zinc-400 hover:text-zinc-200'
                }`}
              >
                Ghibli 2D
              </button>
            </div>
            <button
              type="submit"
              disabled={busy || !name.trim()}
              className="w-full rounded-md bg-emerald-600 py-1.5 text-xs font-semibold text-white transition hover:bg-emerald-500 disabled:opacity-50"
            >
              บันทึกโปรเจกต์
            </button>
          </form>
        )}

        {projects.length === 0 ? (
          <div className="rounded-lg border border-dashed border-zinc-800 p-3 text-center text-xs text-zinc-500">
            ยังไม่มีโปรเจกต์ กด &ldquo;สร้างใหม่&rdquo; เพื่อเริ่มต้น
          </div>
        ) : (
          <div className="max-h-44 space-y-1 overflow-y-auto pr-1">
            {projects.map((proj) => {
              const active = proj.id === activeProjectId;
              return (
                <div
                  key={proj.id}
                  className={`group flex items-center justify-between rounded-lg border px-2.5 py-2 text-xs transition ${
                    active
                      ? 'border-indigo-500/60 bg-indigo-500/15 text-zinc-100'
                      : 'border-transparent bg-zinc-900/50 text-zinc-300 hover:border-zinc-800 hover:bg-zinc-900'
                  }`}
                >
                  <button
                    type="button"
                    onClick={() => void selectProject(proj.id)}
                    className="flex flex-1 flex-col items-start text-left"
                  >
                    <span className="font-medium">{proj.name}</span>
                    <span className="text-[10px] text-zinc-400">
                      {proj.style === 'pixel_art' ? 'Pixel Art' : 'Ghibli 2D'} • {proj.id}
                    </span>
                  </button>
                  <button
                    type="button"
                    onClick={() => void deleteProject(proj.id)}
                    className="rounded p-1 text-zinc-500 opacity-0 transition hover:bg-rose-500/20 hover:text-rose-400 group-hover:opacity-100"
                    title="ลบโปรเจกต์"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </button>
                </div>
              );
            })}
          </div>
        )}
      </div>

      <div className="flex flex-1 flex-col overflow-hidden p-3">
        <div className="mb-2 flex items-center justify-between">
          <h2 className="text-xs font-semibold tracking-wider text-zinc-400 uppercase">
            Master Blueprint &amp; ภาพอ้างอิง
          </h2>
          <button
            type="button"
            disabled={!activeProjectId || busy}
            onClick={() => fileInputRef.current?.click()}
            className="inline-flex items-center gap-1 rounded-md border border-zinc-700 bg-zinc-900 px-2 py-1 text-[11px] font-medium text-zinc-200 transition hover:border-indigo-500/50 hover:text-indigo-200 disabled:opacity-40"
          >
            <ImagePlus className="h-3.5 w-3.5" />
            <span>อัปโหลด</span>
          </button>
          <input
            ref={fileInputRef}
            type="file"
            accept="image/png,image/jpeg,image/webp"
            onChange={(e) => void handleFileChange(e)}
            className="hidden"
          />
        </div>

        <label className="mb-2.5 flex cursor-pointer items-center gap-2 text-[11px] text-zinc-400">
          <input
            type="checkbox"
            checked={asBlueprint}
            onChange={(e) => setAsBlueprint(e.target.checked)}
            className="rounded border-zinc-700 bg-zinc-900 accent-indigo-500"
          />
          <span>ตั้งภาพที่อัปโหลดเป็น Master Blueprint</span>
        </label>

        {error && (
          <div className="mb-2 rounded-md border border-rose-500/40 bg-rose-500/10 px-2 py-1.5 text-[11px] text-rose-300">
            {error}
          </div>
        )}

        <div className="flex-1 space-y-2 overflow-y-auto pr-1">
          {refs.length === 0 ? (
            <p className="rounded-lg border border-dashed border-zinc-800 p-3 text-center text-[11px] text-zinc-500">
              {activeProjectId
                ? 'ยังไม่มีภาพอ้างอิง อัปโหลด PNG/JPG เพื่อใช้กับ sprite-gen หรือ OpenBone'
                : 'เลือกโปรเจกต์เพื่อจัดการภาพอ้างอิง'}
            </p>
          ) : (
            refs.map((ref) => (
              <div
                key={ref.filename}
                className="group overflow-hidden rounded-lg border border-zinc-800 bg-zinc-900/70"
              >
                <div className="relative aspect-square w-full bg-zinc-950/90">
                  <img
                    src={ref.url}
                    alt={ref.filename}
                    className="h-full w-full object-contain p-1.5"
                    loading="lazy"
                  />
                  {ref.is_master_blueprint && (
                    <span className="absolute top-1.5 left-1.5 inline-flex items-center gap-1 rounded bg-amber-500/20 px-1.5 py-0.5 text-[10px] font-semibold text-amber-300 backdrop-blur">
                      <Star className="h-2.5 w-2.5 fill-amber-300" />
                      Blueprint
                    </span>
                  )}
                  <button
                    type="button"
                    onClick={() => void deleteRef(ref.filename)}
                    className="absolute top-1.5 right-1.5 rounded bg-zinc-950/80 p-1 text-zinc-400 opacity-0 transition hover:text-rose-400 group-hover:opacity-100"
                    title="ลบภาพอ้างอิง"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </button>
                </div>
                <div className="truncate border-t border-zinc-800/80 px-2 py-1 text-[11px] text-zinc-300">
                  {ref.filename}
                </div>
              </div>
            ))
          )}
        </div>
      </div>
    </aside>
  );
}
