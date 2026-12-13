import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { App } from '../App';
import { useStudioStore } from '../store';

const MOCK_ENGINES = {
  agy: {
    available: true,
    binary_path: '/Users/mbkkprajukk/.local/bin/agy',
    version: '1.2.3',
    error: null,
  },
  sprite_gen: {
    available: true,
    command: 'sprite-gen',
    version: '0.4.1',
    error: null,
  },
  openbone_mcp: {
    available: true,
    tool_count: 155,
    server_version: '0.9.0',
    error: null,
  },
  openbone_editor: {
    available: true,
    url: 'http://127.0.0.1:5174',
    status_code: 200,
    error: null,
  },
  sprite_forge: {
    available: true,
    skills_dir: '/Users/test/.claude/skills',
    skills_count: 5,
    overall: 'OK',
    ffmpeg_ok: true,
    numpy_ok: true,
    scipy_ok: true,
    video_api_routes: { xai: false, fal: false, byteplus: false },
    clip_upload_ready: true,
    error: null,
  },
};

const MOCK_PROJECTS = [
  {
    id: 'knight-hero',
    name: 'Knight Hero',
    style: 'pixel_art' as const,
    created_at: '2026-12-13T10:00:00Z',
    master_blueprint: 'refs/hero_sheet.png',
  },
];

const MOCK_REFS = [
  {
    filename: 'hero_sheet.png',
    rel_path: 'refs/hero_sheet.png',
    url: '/api/projects/knight-hero/files/refs/hero_sheet.png',
    size_bytes: 12345,
    is_master_blueprint: true,
  },
];

function createFetchMock(projects = MOCK_PROJECTS) {
  return vi.fn(async (input: RequestInfo | URL) => {
    const url = typeof input === 'string' ? input : input.toString();
    if (url.endsWith('/api/engines/status')) {
      return new Response(JSON.stringify(MOCK_ENGINES), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      });
    }
    if (url.endsWith('/api/projects')) {
      return new Response(JSON.stringify(projects), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      });
    }
    if (url.includes('/refs')) {
      return new Response(JSON.stringify(MOCK_REFS), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      });
    }
    if (url.includes('/spritegen/runs')) {
      return new Response(JSON.stringify({ runs: [] }), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      });
    }
    if (url.includes('/spritegen/curation/status')) {
      return new Response(JSON.stringify({ running: false, url: null, port: null }), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      });
    }
    if (url.endsWith('/api/sprite-forge/doctor')) {
      return new Response(JSON.stringify(MOCK_ENGINES.sprite_forge), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      });
    }
    if (url.includes('/sprite-forge/clips')) {
      return new Response(JSON.stringify({ clips: [] }), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      });
    }
    return new Response(JSON.stringify({}), {
      status: 200,
      headers: { 'Content-Type': 'application/json' },
    });
  });
}

describe('Ezy-Rig v2 Studio App', () => {
  beforeEach(() => {
    useStudioStore.setState({
      activeTab: 'orchestrator',
      engines: null,
      enginesLoading: false,
      enginesError: null,
      projects: [],
      activeProjectId: null,
      projectsLoading: false,
      refs: [],
      refsLoading: false,
    });
    vi.stubGlobal('fetch', createFetchMock());
  });

  afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it('renders TopBar with Ezy-Rig v2 branding and all 4 engine health pills', async () => {
    render(<App />);

    const header = screen.getByRole('banner');
    expect(within(header).getByText('Ezy-Rig v2')).toBeInTheDocument();

    await waitFor(() => {
      expect(within(header).getByText('agy')).toBeInTheDocument();
      expect(within(header).getByText('sprite-gen')).toBeInTheDocument();
      expect(within(header).getByText('Sprite Forge')).toBeInTheDocument();
      expect(within(header).getByText('OpenBone MCP')).toBeInTheDocument();
      expect(within(header).getByText(/155 tools/i)).toBeInTheDocument();
      expect(within(header).getByText('OpenBone Editor')).toBeInTheDocument();
    });
  });

  it('renders Orchestrator tab by default with 3 workflow presets and chat composer', async () => {
    render(<App />);

    await waitFor(() => {
      expect(screen.getByRole('tab', { name: /AI คุมระบบ \(Orchestrator\)/i })).toHaveAttribute(
        'aria-selected',
        'true',
      );
    });

    expect(screen.getByRole('button', { name: /เจนสไปรต์ชีตด้วย sprite-gen/i })).toBeInTheDocument();
    expect(
      screen.getByRole('button', { name: /Auto-Rig \+ Mesh\/IK\/Physics ใน OpenBone/i }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole('button', { name: /ทำคอมโบ State Machine \+ เรนเดอร์ GIF/i }),
    ).toBeInTheDocument();
    expect(screen.getByPlaceholderText(/สั่งงาน AI ภาษาไทย/i)).toBeInTheDocument();
  });

  it('switches to sprite-gen tab and displays Decontam, pixel_unfake, Curation Webview, and Godot 4 export controls', async () => {
    const user = userEvent.setup();
    render(<App />);

    const spriteTab = screen.getByRole('tab', { name: /สไปรต์ชีต \(sprite-gen\)/i });
    await user.click(spriteTab);

    expect(spriteTab).toHaveAttribute('aria-selected', 'true');
    expect(screen.getByLabelText(/pixel_unfake/i)).toBeInTheDocument();
    expect(screen.getByLabelText(/Decontam/i)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Curation Webview/i })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /ส่งออก Godot 4.*\.tres\/\.tscn/i })).toBeInTheDocument();
  });

  it('switches to OpenBone tab and displays Web Editor toggle and Auto-Rig/Mesh/IK/Physics/Render/Godot 4 controls', async () => {
    const user = userEvent.setup();
    render(<App />);

    const openboneTab = screen.getByRole('tab', { name: /ริก 2D โปร \(OpenBone\)/i });
    await user.click(openboneTab);

    expect(openboneTab).toHaveAttribute('aria-selected', 'true');
    expect(
      screen.getByRole('button', {
        name: /ซ่อน\/แสดง OpenBone Editor|แสดง OpenBone Editor|ซ่อน OpenBone Editor/i,
      }),
    ).toBeInTheDocument();
    expect(screen.getByRole('link', { name: /เปิดแท็บใหม่/i })).toHaveAttribute(
      'href',
      'http://127.0.0.1:5174',
    );
    expect(screen.getByRole('button', { name: /Auto-Rig/i })).toBeInTheDocument();
    expect(screen.getByLabelText(/Weighted Mesh/i)).toBeInTheDocument();
    expect(screen.getByLabelText(/IK Constraints/i)).toBeInTheDocument();
    expect(screen.getByLabelText(/Physics/i)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /เรนเดอร์เฟรม/i })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /เรนเดอร์ GIF/i })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /ส่งออก Godot 4/i })).toBeInTheDocument();
    expect(screen.getByText(/สร้างท่าวิ่ง\/เดิน Gait IK \(0px Drift\)/i)).toBeInTheDocument();
  });

  it('switches to Sprite Forge tab and displays doctor status, clip upload, OKLab Colour Lock, and Lock Feet toggles', async () => {
    const user = userEvent.setup();
    render(<App />);

    const forgeTab = screen.getByRole('tab', { name: /วิดีโอเป็นสไปรต์ \(Sprite Forge\)/i });
    await user.click(forgeTab);

    expect(forgeTab).toHaveAttribute('aria-selected', 'true');
    await waitFor(() => {
      expect(screen.getByText(/Forge Doctor:/i)).toBeInTheDocument();
    });
    expect(screen.getByLabelText(/OKLab Colour Lock/i)).toBeInTheDocument();
    expect(screen.getByLabelText(/ล็อกเท้า \(Lock Feet\)/i)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /เริ่มแปลงวิดีโอเป็นสไปรต์/i })).toBeInTheDocument();
  });

  it('handles an empty project list gracefully', async () => {
    vi.stubGlobal('fetch', createFetchMock([]));
    render(<App />);

    await waitFor(() => {
      expect(screen.getByText(/ยังไม่มีโปรเจกต์/i)).toBeInTheDocument();
    });
  });
});
