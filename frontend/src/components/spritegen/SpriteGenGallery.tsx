import { RefreshCw } from 'lucide-react';
import type { SpriteGenFramesResponse, SpriteGenRunSummary } from '../../types';

interface SpriteGenGalleryProps {
  runs: SpriteGenRunSummary[];
  runName: string;
  framesData: SpriteGenFramesResponse | null;
  logs: string[];
  onSelectRun: (runName: string) => void;
  onRefresh: () => void;
}

export function SpriteGenGallery({
  runs,
  runName,
  framesData,
  logs,
  onSelectRun,
  onRefresh,
}: SpriteGenGalleryProps) {
  const stateEntries = Object.entries(framesData?.states ?? {});

  return (
    <div className="flex flex-col gap-3 lg:col-span-7">
      <div className="rounded-xl border border-zinc-800/80 bg-zinc-900/60 p-3.5">
        <div className="mb-2 flex items-center justify-between">
          <h3 className="text-xs font-semibold text-zinc-200">
            แกลเลอรีเฟรมและ Atlas ({runs.length} รอบ)
          </h3>
          <button
            type="button"
            onClick={onRefresh}
            className="inline-flex items-center gap-1 rounded-md border border-zinc-700 px-2 py-1 text-[11px] text-zinc-300 hover:bg-zinc-800"
          >
            <RefreshCw className="h-3 w-3" />
            <span>โหลดเฟรม</span>
          </button>
        </div>

        {runs.length > 0 && (
          <div className="mb-2.5 flex flex-wrap gap-1.5">
            {runs.map((r) => (
              <button
                key={r.run_name}
                type="button"
                onClick={() => onSelectRun(r.run_name)}
                className={`rounded-md border px-2 py-0.5 text-[11px] ${
                  r.run_name === runName
                    ? 'border-indigo-500 bg-indigo-500/20 text-indigo-200'
                    : 'border-zinc-700 bg-zinc-950 text-zinc-400'
                }`}
              >
                {r.run_name}
              </button>
            ))}
          </div>
        )}

        {framesData?.atlas_url && (
          <div className="mb-3 rounded-lg border border-zinc-800 bg-zinc-950 p-2">
            <div className="mb-1 text-[11px] text-zinc-400">Sprite Sheet Atlas</div>
            <img
              src={framesData.atlas_url}
              alt="Sprite sheet atlas"
              className="max-h-48 w-full object-contain"
            />
          </div>
        )}

        {stateEntries.length === 0 ? (
          <p className="rounded-lg border border-dashed border-zinc-800 p-4 text-center text-xs text-zinc-500">
            ยังไม่มีเฟรมที่แยกไว้ รันขั้นตอน Prepare → Gen-Set → Extract เพื่อดูพรีวิวที่นี่
          </p>
        ) : (
          <div className="max-h-56 space-y-2 overflow-y-auto pr-1">
            {stateEntries.map(([stateName, items]) => (
              <div key={stateName}>
                <div className="mb-1 text-[11px] font-medium text-zinc-300">
                  {stateName} ({items.length} เฟรม)
                </div>
                <div className="flex flex-wrap gap-1.5">
                  {items.map((f) => (
                    <img
                      key={f.rel_path}
                      src={f.url}
                      alt={f.filename}
                      className="h-14 w-14 rounded border border-zinc-800 bg-zinc-950 object-contain p-0.5"
                    />
                  ))}
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      <div className="flex flex-1 flex-col rounded-xl border border-zinc-800/80 bg-zinc-950 p-3">
        <div className="mb-1.5 text-xs font-semibold text-zinc-400">
          บันทึกการทำงานสด (Live SSE Log)
        </div>
        <pre className="min-h-40 flex-1 overflow-y-auto rounded-lg bg-black/50 p-2.5 font-mono text-[11px] leading-relaxed text-zinc-300">
          {logs.length === 0 ? 'พร้อมรันคำสั่ง sprite-gen...' : logs.join('\n')}
        </pre>
      </div>
    </div>
  );
}
