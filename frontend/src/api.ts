import type { Candidate, FiguresResponse, Gender, Meme, MemePresets, PromptPreview, Tier } from "./types";

const BASE = "/api";

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${BASE}${path}`, {
    headers: { "Content-Type": "application/json" },
    ...init,
  });
  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    throw new Error(body.detail ? String(body.detail) : `${res.status} ${res.statusText}`);
  }
  return res.json() as Promise<T>;
}

export const api = {
  listFigures: () => request<FiguresResponse>("/figures"),

  setOverrides: (personId: string, overrides: { tier?: Tier; gender?: Gender }) =>
    request<{ ok: true }>(`/figures/${personId}/overrides`, {
      method: "POST",
      body: JSON.stringify(overrides),
    }),

  // gender omitted (or undefined) -> server uses the figure's auto-detected/overridden default
  promptPreview: (personId: string, body: { gender?: Gender; style_preset: string }) =>
    request<PromptPreview>(`/figures/${personId}/prompt-preview`, {
      method: "POST",
      body: JSON.stringify(body),
    }),

  generateCandidate: (
    personId: string,
    body: {
      prompt: string;
      negative_prompt?: string;
      style_preset: string;
      seed: number;
      steps?: number;
      width?: number;
      height?: number;
    },
  ) =>
    request<{ file_path: string; generation_seconds: number; peak_memory_mb: number; model_id: string }>(
      `/figures/${personId}/generate`,
      { method: "POST", body: JSON.stringify(body) },
    ),

  listCandidates: (personId: string) => request<Candidate[]>(`/figures/${personId}/candidates`),

  candidateImageUrl: (personId: string, seed: number) => `${BASE}/figures/${personId}/candidates/${seed}/image`,

  deleteCandidate: (personId: string, seed: number) =>
    request<{ ok: true }>(`/figures/${personId}/candidates/${seed}`, { method: "DELETE" }),

  confirmCandidate: (personId: string, seed: number) =>
    request<{ ok: true; note: string }>(`/figures/${personId}/candidates/confirm`, {
      method: "POST",
      body: JSON.stringify({ seed }),
    }),

  unconfirmCandidate: (personId: string) =>
    request<{ ok: true }>(`/figures/${personId}/candidates/unconfirm`, { method: "POST" }),

  // Step 5 — writes to the production Supabase project (Storage + persons +
  // portrait_generations). Only call this when the user has explicitly asked to
  // publish this specific confirmed figure. force must be true when the figure is
  // `locked` (a real, non-AI image already exists) — see Figure.locked.
  publish: (personId: string, forceOverwriteExisting = false) =>
    request<{ ok: true; thumbnail_url: string; previous_thumbnail_url: string | null }>(
      `/figures/${personId}/publish`,
      { method: "POST", body: JSON.stringify({ force_overwrite_existing_image: forceOverwriteExisting }) },
    ),

  // Also writes to production — restores persons.thumbnail/is_ai_generated to whatever
  // they were right before this app's last publish() for this person.
  undoPublish: (personId: string) =>
    request<{ ok: true; restored_thumbnail_url: string | null }>(`/figures/${personId}/undo-publish`, {
      method: "POST",
    }),

  // ---- 짤 모드 (local only — never touches Supabase)
  memePresets: () => request<MemePresets>("/memes/presets"),

  memePromptPreview: (body: { scene: string; style_preset: string; reaction: string; person_id?: string | null }) =>
    request<{ prompt: string; negative_prompt: string; style_preset: string }>("/memes/prompt-preview", {
      method: "POST",
      body: JSON.stringify(body),
    }),

  generateMeme: (body: {
    prompt: string;
    scene: string;
    style_preset: string;
    aspect: string;
    person_id?: string | null;
    seed?: number;
    fast_preview?: boolean;
    top_text?: string;
    bottom_text?: string;
    caption_layout?: string;
  }) => request<Meme>("/memes/generate", { method: "POST", body: JSON.stringify(body) }),

  listMemes: () => request<Meme[]>("/memes"),

  updateMemeCaptions: (id: number, body: { top_text: string; bottom_text: string; caption_layout: string }) =>
    request<Meme>(`/memes/${id}/captions`, { method: "PUT", body: JSON.stringify(body) }),

  deleteMeme: (id: number) => request<{ ok: true }>(`/memes/${id}`, { method: "DELETE" }),

  // Query params override the saved captions for a live preview (nothing saved).
  memeRenderedUrl: (
    id: number,
    captions?: { top_text: string; bottom_text: string; layout: string },
    download = false,
  ) => {
    const q = new URLSearchParams();
    if (captions) {
      q.set("top_text", captions.top_text);
      q.set("bottom_text", captions.bottom_text);
      q.set("layout", captions.layout);
    }
    if (download) q.set("download", "true");
    const qs = q.toString();
    return `${BASE}/memes/${id}/rendered${qs ? `?${qs}` : ""}`;
  },
};
