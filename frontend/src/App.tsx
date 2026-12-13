import { useEffect } from 'react';
import { Bone, Bot, Clapperboard, Grid2X2 } from 'lucide-react';
import { ProjectSidebar, TopBar } from './components/layout';
import { OpenBoneTab } from './components/openbone';
import { OrchestratorTab } from './components/orchestrator';
import { SpriteForgeTab } from './components/spriteforge';
import { SpriteGenTab } from './components/spritegen';
import { useStudioStore } from './store';
import type { StudioTab } from './types';

const TABS: { id: StudioTab; label: string; icon: typeof Bot }[] = [
  { id: 'orchestrator', label: 'AI คุมระบบ (Orchestrator)', icon: Bot },
  { id: 'spritegen', label: 'สไปรต์ชีต (sprite-gen)', icon: Grid2X2 },
  { id: 'openbone', label: 'ริก 2D โปร (OpenBone)', icon: Bone },
  { id: 'spriteforge', label: 'วิดีโอเป็นสไปรต์ (Sprite Forge)', icon: Clapperboard },
];

export function App() {
  const activeTab = useStudioStore((s) => s.activeTab);
  const setActiveTab = useStudioStore((s) => s.setActiveTab);
  const fetchEngines = useStudioStore((s) => s.fetchEngines);
  const fetchProjects = useStudioStore((s) => s.fetchProjects);

  useEffect(() => {
    void fetchEngines();
    void fetchProjects();
  }, [fetchEngines, fetchProjects]);

  return (
    <div className="flex h-screen flex-col overflow-hidden bg-zinc-950 text-zinc-100">
      <TopBar />

      <div className="flex min-h-0 flex-1 overflow-hidden">
        <ProjectSidebar />

        <main className="flex min-w-0 flex-1 flex-col overflow-hidden bg-zinc-950">
          <div
            role="tablist"
            aria-label="โหมดการทำงาน Ezy-Rig v2"
            className="flex shrink-0 items-center gap-1 border-b border-zinc-800/80 bg-zinc-950/90 px-4 pt-2"
          >
            {TABS.map((tab) => {
              const Icon = tab.icon;
              const selected = activeTab === tab.id;
              return (
                <button
                  key={tab.id}
                  type="button"
                  role="tab"
                  aria-selected={selected}
                  onClick={() => setActiveTab(tab.id)}
                  className={`inline-flex items-center gap-2 rounded-t-lg border-b-2 px-4 py-2.5 text-xs font-semibold transition ${
                    selected
                      ? 'border-indigo-500 bg-zinc-900/90 text-indigo-300'
                      : 'border-transparent text-zinc-400 hover:bg-zinc-900/40 hover:text-zinc-200'
                  }`}
                >
                  <Icon className="h-4 w-4" />
                  <span>{tab.label}</span>
                </button>
              );
            })}
          </div>

          <div className="min-h-0 flex-1 overflow-hidden">
            {activeTab === 'orchestrator' && <OrchestratorTab />}
            {activeTab === 'spritegen' && <SpriteGenTab />}
            {activeTab === 'openbone' && <OpenBoneTab />}
            {activeTab === 'spriteforge' && <SpriteForgeTab />}
          </div>
        </main>
      </div>
    </div>
  );
}
