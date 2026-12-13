import { CheckCircle2, Download, Film, Grid2X2 } from 'lucide-react';
import type { SpriteForgeResult } from '../../types';

interface SpriteForgeResultCardProps {
  result: SpriteForgeResult;
}

export function SpriteForgeResultCard({ result }: SpriteForgeResultCardProps) {
  const qaText = JSON.stringify(result.qa, null, 2);

  return (
    <div className="space-y-3 rounded-xl border border-emerald-500/30 bg-zinc-900/70 p-4 text-xs">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <CheckCircle2 className="h-4 w-4 text-emerald-400" />
          <span className="font-semibold text-zinc-100">
            ประมวลผลสำเร็จ: {result.action} ({result.finish.toUpperCase()})
          </span>
          <span className="rounded bg-zinc-800 px-2 py-0.5 text-[11px] text-zinc-300">
            {result.frame_count} เฟรม @ {result.fps} FPS
          </span>
        </div>

        <a
          href={result.godot_zip_url}
          download
          className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3 py-1.5 font-semibold text-white transition hover:bg-emerald-500"
        >
          <Download className="h-3.5 w-3.5" />
          <span>ดาวน์โหลด Godot 4 .tres/.tscn ZIP</span>
        </a>
      </div>

      <div className="grid grid-cols-1 gap-3 md:grid-cols-12">
        <div className="rounded-lg border border-zinc-800 bg-zinc-950 p-2.5 md:col-span-4">
          <div className="mb-1.5 flex items-center gap-1.5 text-[11px] font-medium text-zinc-400">
            <Film className="h-3.5 w-3.5 text-amber-400" />
            <span>พรีวิวแอนิเมชัน (GIF)</span>
          </div>
          <img
            src={result.preview_gif_url}
            alt="Sprite Forge Loop GIF"
            className="mx-auto max-h-52 rounded object-contain"
          />
        </div>

        <div className="rounded-lg border border-zinc-800 bg-zinc-950 p-2.5 md:col-span-8">
          <div className="mb-1.5 flex items-center gap-1.5 text-[11px] font-medium text-zinc-400">
            <Grid2X2 className="h-3.5 w-3.5 text-sky-400" />
            <span>Contact Sheet ({result.frame_count} เฟรม)</span>
          </div>
          <img
            src={result.contact_sheet_url}
            alt="Sprite Forge Contact Sheet"
            className="max-h-52 w-full rounded object-contain"
          />
        </div>
      </div>

      <details className="rounded-lg border border-zinc-800 bg-zinc-950/80 p-2.5">
        <summary className="cursor-pointer font-medium text-zinc-300">
          ดูรายงาน QA จริงจาก agent-sprite-forge (matte / finish / register)
        </summary>
        <pre className="mt-2 max-h-48 overflow-auto whitespace-pre-wrap font-mono text-[11px] text-zinc-400">
          {qaText}
        </pre>
      </details>
    </div>
  );
}
