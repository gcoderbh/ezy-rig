export type ProjectStyle = 'pixel_art' | 'ghibli_2d';
export type StudioTab = 'orchestrator' | 'spritegen' | 'openbone' | 'spriteforge';

export interface ProjectMeta {
  id: string;
  name: string;
  style: ProjectStyle;
  created_at: string;
  master_blueprint: string | null;
}

export interface RefItem {
  filename: string;
  rel_path: string;
  url: string;
  size_bytes: number;
  is_master_blueprint: boolean;
}

export interface AgyStatus {
  available: boolean;
  binary_path: string;
  version: string | null;
  error: string | null;
}

export interface SpriteGenStatus {
  available: boolean;
  command: string | null;
  version: string | null;
  error: string | null;
}

export interface OpenBoneMcpStatus {
  available: boolean;
  tool_count: number;
  server_version: string | null;
  error: string | null;
}

export interface OpenBoneEditorStatus {
  available: boolean;
  url: string;
  status_code: number | null;
  error: string | null;
}

export interface SpriteForgeStatus {
  available: boolean;
  skills_dir: string;
  skills_count: number;
  overall: string | null;
  ffmpeg_ok: boolean;
  numpy_ok: boolean;
  scipy_ok: boolean;
  video_api_routes: Record<string, boolean>;
  clip_upload_ready: boolean;
  error: string | null;
}

export interface EngineStatusResponse {
  agy: AgyStatus;
  sprite_gen: SpriteGenStatus;
  openbone_mcp: OpenBoneMcpStatus;
  openbone_editor: OpenBoneEditorStatus;
  sprite_forge?: SpriteForgeStatus;
}

export interface ArtifactPreview {
  filename: string;
  rel_path: string;
  url: string;
  kind: 'image' | 'gif';
}

export interface ToolStatusItem {
  tool: string;
  tool_use_id?: string | null;
  status: 'running' | 'completed' | 'error';
}

export interface ChatMessage {
  id: string;
  role: 'user' | 'assistant' | 'system';
  text: string;
  tools?: ToolStatusItem[];
  artifacts?: ArtifactPreview[];
  attachedRefs?: string[];
  error?: string;
}

export interface SpriteGenRunSummary {
  run_name: string;
  has_atlas: boolean;
  has_manifest: boolean;
  atlas_url: string | null;
}

export interface SpriteGenFrameItem {
  filename: string;
  rel_path: string;
  url: string;
}

export interface SpriteGenFramesResponse {
  run_name: string;
  atlas_url: string | null;
  has_manifest: boolean;
  states: Record<string, SpriteGenFrameItem[]>;
}

export interface CurationStatus {
  running: boolean;
  url: string | null;
  port: number | null;
}

export interface GodotExportResponse {
  download_url: string;
  rel_path?: string;
  zip_path?: string;
  files?: string[];
  size_bytes?: number;
  mode?: string;
}

export interface OpenBoneRenderResponse {
  preview_url: string;
  rel_path: string;
  mime_type: string;
  size_bytes: number;
}

export interface SpriteForgeClipItem {
  filename: string;
  rel_path: string;
  url: string;
  size_bytes: number;
}

export interface SpriteForgeResult {
  run_id: string;
  action: string;
  finish: string;
  fps: number;
  frame_count: number;
  contact_sheet_url: string;
  preview_gif_url: string;
  godot_zip_url: string;
  godot_zip_rel_path: string;
  qa: Record<string, unknown>;
}

export interface OpenBoneGaitReport {
  animation_name: string;
  mode: 'run' | 'walk';
  frames: number;
  fps: number;
  duration: number;
  stride_world_units: number;
  stance_fraction: number;
  lift_height: number;
  torso_lean_deg: number;
  leg_length_px: number;
  max_reach_ratio: number;
  max_foot_drift_px: number;
  ik_clamps: number;
  planted_runs: Record<string, number[]>;
}

export interface OpenBoneGaitResponse {
  ok: boolean;
  obone_rel_path: string;
  sheet_url: string;
  travel_url: string;
  gif_url: string;
  gait_report: OpenBoneGaitReport;
}
