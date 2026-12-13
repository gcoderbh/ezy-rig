import { ExternalLink, RefreshCw, Sparkles } from 'lucide-react';
import { useStudioStore } from '../../store';

function StatusDot({ ok }: { ok: boolean | undefined }) {
  return (
    <span
      className={`inline-block h-2 w-2 rounded-full ${
        ok ? 'bg-emerald-400 shadow-[0_0_8px_rgba(52,211,153,0.6)]' : 'bg-rose-500'
      }`}
    />
  );
}

export function TopBar() {
  const engines = useStudioStore((s) => s.engines);
  const loading = useStudioStore((s) => s.enginesLoading);
  const fetchEngines = useStudioStore((s) => s.fetchEngines);

  const editorUrl = engines?.openbone_editor.url ?? 'http://127.0.0.1:5174';

  return (
    <header className="flex h-14 shrink-0 items-center justify-between border-b border-zinc-800/80 bg-zinc-950/95 px-4 backdrop-blur">
      <div className="flex items-center gap-2.5">
        <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-gradient-to-br from-indigo-500 to-violet-600 shadow-sm">
          <Sparkles className="h-4 w-4 text-white" />
        </div>
        <div className="leading-tight">
          <h1 className="text-sm font-semibold tracking-tight text-zinc-100">Ezy-Rig v2</h1>
          <p className="text-[11px] text-zinc-400">สตูดิโอ 2D &amp; AI Orchestrator</p>
        </div>
      </div>

      <div className="flex flex-wrap items-center gap-2">
        <div
          className="flex items-center gap-1.5 rounded-full border border-zinc-800 bg-zinc-900/90 px-2.5 py-1 text-xs text-zinc-200"
          title={engines?.agy.error ?? engines?.agy.binary_path ?? 'agy CLI'}
        >
          <StatusDot ok={engines?.agy.available} />
          <span className="font-medium">agy</span>
          {engines?.agy.version && (
            <span className="text-[10px] text-zinc-400">{engines.agy.version}</span>
          )}
        </div>

        <div
          className="flex items-center gap-1.5 rounded-full border border-zinc-800 bg-zinc-900/90 px-2.5 py-1 text-xs text-zinc-200"
          title={engines?.sprite_gen.error ?? engines?.sprite_gen.command ?? 'sprite-gen'}
        >
          <StatusDot ok={engines?.sprite_gen.available} />
          <span className="font-medium">sprite-gen</span>
        </div>

        <div
          className="flex items-center gap-1.5 rounded-full border border-zinc-800 bg-zinc-900/90 px-2.5 py-1 text-xs text-zinc-200"
          title={
            engines?.sprite_forge?.error ??
            `Sprite Forge (${engines?.sprite_forge?.skills_count ?? 0} skills · scipy=${engines?.sprite_forge?.scipy_ok ? 'OK' : 'off'})`
          }
        >
          <StatusDot ok={engines?.sprite_forge?.available} />
          <span className="font-medium">Sprite Forge</span>
          {engines?.sprite_forge?.scipy_ok && (
            <span className="rounded bg-emerald-500/20 px-1.5 py-0.5 text-[10px] font-medium text-emerald-300">
              scipy
            </span>
          )}
        </div>

        <div
          className="flex items-center gap-1.5 rounded-full border border-zinc-800 bg-zinc-900/90 px-2.5 py-1 text-xs text-zinc-200"
          title={engines?.openbone_mcp.error ?? 'OpenBone MCP stdio server'}
        >
          <StatusDot ok={engines?.openbone_mcp.available} />
          <span className="font-medium">OpenBone MCP</span>
          <span className="rounded bg-indigo-500/20 px-1.5 py-0.5 text-[10px] font-medium text-indigo-300">
            {engines?.openbone_mcp.tool_count ?? 0} tools
          </span>
        </div>

        <a
          href={editorUrl}
          target="_blank"
          rel="noreferrer"
          className="flex items-center gap-1.5 rounded-full border border-zinc-800 bg-zinc-900/90 px-2.5 py-1 text-xs text-zinc-200 transition hover:border-indigo-500/50 hover:text-indigo-200"
          title={engines?.openbone_editor.error ?? `เปิด ${editorUrl}`}
        >
          <StatusDot ok={engines?.openbone_editor.available} />
          <span className="font-medium">OpenBone Editor</span>
          <ExternalLink className="h-3 w-3 text-zinc-400" />
        </a>

        <button
          type="button"
          onClick={() => void fetchEngines()}
          disabled={loading}
          className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-800 bg-zinc-900 px-2.5 py-1 text-xs font-medium text-zinc-300 transition hover:border-zinc-700 hover:bg-zinc-800 disabled:opacity-50"
          title="รีเฟรชสถานะเอนจิน"
        >
          <RefreshCw className={`h-3.5 w-3.5 ${loading ? 'animate-spin' : ''}`} />
          <span>รีเฟรช</span>
        </button>
      </div>
    </header>
  );
}
