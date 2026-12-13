import type {
  CurationStatus,
  EngineStatusResponse,
  GodotExportResponse,
  OpenBoneGaitResponse,
  OpenBoneRenderResponse,
  ProjectMeta,
  ProjectStyle,
  RefItem,
  SpriteForgeClipItem,
  SpriteForgeStatus,
  SpriteGenFramesResponse,
  SpriteGenRunSummary,
} from '../types';

async function requestJson<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, init);
  if (!res.ok) {
    let detail = `HTTP ${res.status}`;
    try {
      const payload = (await res.json()) as { detail?: string };
      if (payload.detail) detail = payload.detail;
    } catch {
      // keep status message
    }
    throw new Error(detail);
  }
  return (await res.json()) as T;
}

export const api = {
  getEngineStatus: () => requestJson<EngineStatusResponse>('/api/engines/status'),

  listProjects: () => requestJson<ProjectMeta[]>('/api/projects'),

  createProject: (name: string, style: ProjectStyle) =>
    requestJson<ProjectMeta>('/api/projects', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ name, style }),
    }),

  deleteProject: (projectId: string) =>
    requestJson<{ deleted: boolean; id: string }>(`/api/projects/${projectId}`, {
      method: 'DELETE',
    }),

  listRefs: (projectId: string) =>
    requestJson<RefItem[]>(`/api/projects/${projectId}/refs`),

  uploadRef: (projectId: string, file: File, isMasterBlueprint: boolean) => {
    const form = new FormData();
    form.append('file', file);
    form.append('is_master_blueprint', String(isMasterBlueprint));
    return requestJson<RefItem>(`/api/projects/${projectId}/refs`, {
      method: 'POST',
      body: form,
    });
  },

  deleteRef: (projectId: string, filename: string) =>
    requestJson<{ deleted: boolean; filename: string }>(
      `/api/projects/${projectId}/refs/${encodeURIComponent(filename)}`,
      { method: 'DELETE' },
    ),

  cancelJob: (jobId: string) =>
    requestJson<{ cancelled: boolean; job_id: string }>(
      `/api/jobs/${encodeURIComponent(jobId)}/cancel`,
      { method: 'POST' },
    ),

  listSpriteGenRuns: (projectId: string) =>
    requestJson<{ runs: SpriteGenRunSummary[] }>(
      `/api/projects/${projectId}/spritegen/runs`,
    ),

  listSpriteGenFrames: (projectId: string, runName: string) =>
    requestJson<SpriteGenFramesResponse>(
      `/api/projects/${projectId}/spritegen/runs/${encodeURIComponent(runName)}/frames`,
    ),

  startCuration: (projectId: string, runName: string) =>
    requestJson<CurationStatus>(`/api/projects/${projectId}/spritegen/curation/start`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ run_name: runName }),
    }),

  stopCuration: (projectId: string) =>
    requestJson<CurationStatus>(`/api/projects/${projectId}/spritegen/curation/stop`, {
      method: 'POST',
    }),

  getCurationStatus: (projectId: string) =>
    requestJson<CurationStatus>(`/api/projects/${projectId}/spritegen/curation/status`),

  exportSpriteGenGodot: (
    projectId: string,
    payload: { run_name: string; character_id?: string; res_mount?: string; style?: ProjectStyle },
  ) =>
    requestJson<GodotExportResponse>(`/api/projects/${projectId}/spritegen/export-godot`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),

  openBoneNew: (
    projectId: string,
    payload: { filename?: string; name?: string; width?: number; height?: number; overwrite?: boolean },
  ) =>
    requestJson<{ ok: boolean; rel_path: string; file_url: string }>(
      `/api/projects/${projectId}/openbone/new`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      },
    ),

  openBoneImportParts: (
    projectId: string,
    files: File[],
    options: { filename?: string; key_color?: boolean; trim?: boolean; attach_to_root?: boolean },
  ) => {
    const form = new FormData();
    for (const file of files) {
      form.append('files', file);
    }
    form.append('filename', options.filename ?? 'character.obone');
    form.append('key_color', String(options.key_color ?? false));
    form.append('trim', String(options.trim ?? false));
    form.append('attach_to_root', String(options.attach_to_root ?? true));
    return requestJson<{ ok: boolean; obone_rel_path: string; parts: { name: string; url: string }[] }>(
      `/api/projects/${projectId}/openbone/import-parts`,
      { method: 'POST', body: form },
    );
  },

  openBoneAutoRig: (
    projectId: string,
    payload: {
      filename?: string;
      ik?: boolean;
      trace_mesh?: boolean;
      auto_weights?: boolean;
      physics?: boolean;
      use_bridge?: boolean;
    },
  ) =>
    requestJson<{ ok: boolean; obone_rel_path: string; steps: string[] }>(
      `/api/projects/${projectId}/openbone/autorig`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      },
    ),

  openBoneRender: (
    projectId: string,
    payload: {
      mode: 'frame' | 'gif';
      filename?: string;
      animation?: string;
      duration?: number;
      fps?: number;
      show_bones?: boolean;
      use_bridge?: boolean;
    },
  ) =>
    requestJson<OpenBoneRenderResponse>(`/api/projects/${projectId}/openbone/render`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),

  openBoneExportGodot: (
    projectId: string,
    payload: {
      mode: 'spritesheet' | 'obone' | 'obonb';
      filename?: string;
      fps?: number;
      transparent?: boolean;
      use_bridge?: boolean;
    },
  ) =>
    requestJson<GodotExportResponse>(`/api/projects/${projectId}/openbone/export-godot`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),

  openBoneApplyGait: (
    projectId: string,
    payload: {
      filename?: string;
      mode: 'run' | 'walk';
      frames?: number;
      fps?: number;
      stride_world_units?: number;
      lift_height?: number;
      torso_lean_deg?: number;
      use_bridge?: boolean;
    },
  ) =>
    requestJson<OpenBoneGaitResponse>(`/api/projects/${projectId}/openbone/apply-gait`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),

  getSpriteForgeDoctor: () => requestJson<SpriteForgeStatus>('/api/sprite-forge/doctor'),

  listSpriteForgeClips: (projectId: string) =>
    requestJson<{ clips: SpriteForgeClipItem[] }>(
      `/api/projects/${projectId}/sprite-forge/clips`,
    ),

  uploadSpriteForgeClip: (projectId: string, file: File) => {
    const form = new FormData();
    form.append('file', file);
    return requestJson<SpriteForgeClipItem>(
      `/api/projects/${projectId}/sprite-forge/upload-clip`,
      {
        method: 'POST',
        body: form,
      },
    );
  },
};
