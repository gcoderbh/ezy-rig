import { create } from 'zustand';
import { api } from '../lib';
import type {
  EngineStatusResponse,
  ProjectMeta,
  ProjectStyle,
  RefItem,
  StudioTab,
} from '../types';

interface StudioState {
  activeTab: StudioTab;
  engines: EngineStatusResponse | null;
  enginesLoading: boolean;
  enginesError: string | null;

  projects: ProjectMeta[];
  activeProjectId: string | null;
  projectsLoading: boolean;

  refs: RefItem[];
  refsLoading: boolean;

  setActiveTab: (tab: StudioTab) => void;
  fetchEngines: () => Promise<void>;
  fetchProjects: () => Promise<void>;
  selectProject: (projectId: string | null) => Promise<void>;
  createProject: (name: string, style: ProjectStyle) => Promise<ProjectMeta>;
  deleteProject: (projectId: string) => Promise<void>;
  fetchRefs: (projectId: string) => Promise<void>;
  uploadRef: (file: File, isMasterBlueprint: boolean) => Promise<void>;
  deleteRef: (filename: string) => Promise<void>;
}

export const useStudioStore = create<StudioState>((set, get) => ({
  activeTab: 'orchestrator',
  engines: null,
  enginesLoading: false,
  enginesError: null,

  projects: [],
  activeProjectId: null,
  projectsLoading: false,

  refs: [],
  refsLoading: false,

  setActiveTab: (tab) => set({ activeTab: tab }),

  fetchEngines: async () => {
    set({ enginesLoading: true, enginesError: null });
    try {
      const data = await api.getEngineStatus();
      set({ engines: data, enginesLoading: false });
    } catch (err) {
      set({
        enginesLoading: false,
        enginesError: err instanceof Error ? err.message : 'ไม่สามารถตรวจสอบสถานะเอนจินได้',
      });
    }
  },

  fetchProjects: async () => {
    set({ projectsLoading: true });
    try {
      const list = await api.listProjects();
      const current = get().activeProjectId;
      const nextId =
        current && list.some((p) => p.id === current)
          ? current
          : list.length > 0
            ? list[0].id
            : null;
      set({ projects: list, activeProjectId: nextId, projectsLoading: false });
      if (nextId) {
        await get().fetchRefs(nextId);
      } else {
        set({ refs: [] });
      }
    } catch {
      set({ projectsLoading: false });
    }
  },

  selectProject: async (projectId) => {
    set({ activeProjectId: projectId });
    if (projectId) {
      await get().fetchRefs(projectId);
    } else {
      set({ refs: [] });
    }
  },

  createProject: async (name, style) => {
    const created = await api.createProject(name, style);
    set((state) => ({
      projects: [created, ...state.projects],
      activeProjectId: created.id,
      refs: [],
    }));
    return created;
  },

  deleteProject: async (projectId) => {
    await api.deleteProject(projectId);
    const remaining = get().projects.filter((p) => p.id !== projectId);
    const nextId =
      get().activeProjectId === projectId
        ? remaining.length > 0
          ? remaining[0].id
          : null
        : get().activeProjectId;
    set({ projects: remaining, activeProjectId: nextId });
    if (nextId) {
      await get().fetchRefs(nextId);
    } else {
      set({ refs: [] });
    }
  },

  fetchRefs: async (projectId) => {
    set({ refsLoading: true });
    try {
      const refs = await api.listRefs(projectId);
      set({ refs, refsLoading: false });
    } catch {
      set({ refs: [], refsLoading: false });
    }
  },

  uploadRef: async (file, isMasterBlueprint) => {
    const projectId = get().activeProjectId;
    if (!projectId) return;
    await api.uploadRef(projectId, file, isMasterBlueprint);
    await get().fetchProjects();
    await get().fetchRefs(projectId);
  },

  deleteRef: async (filename) => {
    const projectId = get().activeProjectId;
    if (!projectId) return;
    await api.deleteRef(projectId, filename);
    await get().fetchRefs(projectId);
  },
}));
