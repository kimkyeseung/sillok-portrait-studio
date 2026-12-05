export type Tier = "S" | "A" | "B";
export type Gender = "male" | "female" | "unknown";
export type GenerationStatus = "not_started" | "has_candidates" | "confirmed";

export interface Figure {
  id: string;
  slug: string;
  name_ko: string;
  name_hanja: string | null;
  name_en: string | null;
  birth_year: number | null;
  death_year: number | null;
  summary: string | null;
  thumbnail: string | null;
  is_alive: boolean;
  is_published: boolean;
  follow_count: number;
  view_count: number;
  era_tags: string[];
  field_tags: string[];
  tier: Tier;
  gender: Gender;
  gender_is_override: boolean; // false = auto-detected (from royal title / summary pronouns), true = manually set
  generation_status: GenerationStatus;
  has_existing_thumbnail: boolean;
  is_ai_generated: boolean;
  locked: boolean; // has_existing_thumbnail && !is_ai_generated — a real (non-AI) image would be overwritten
  priority_rank: number;
}

export interface ExcludedFigure {
  id: string;
  slug: string;
  name_ko: string;
  reasons: string[];
}

export interface FiguresResponse {
  eligible: Figure[];
  excluded: ExcludedFigure[];
}

export interface PromptPreview {
  prompt: string;
  negative_prompt: string;
  era_label: string;
  role_label: string;
  style_preset: string;
  gender_used: Gender;
  negative_prompt_note: string;
}

export interface MemeOption {
  value: string;
  label: string;
}

export interface MemePresets {
  styles: MemeOption[];
  aspects: (MemeOption & { width: number; height: number })[];
  caption_layouts: MemeOption[];
  reactions: MemeOption[];
  defaults: { style_preset: string; aspect: string; caption_layout: string; reaction: string };
}

export interface Meme {
  id: number;
  person_id: string | null;
  scene: string;
  style_preset: string;
  aspect: string;
  prompt: string;
  seed: number;
  steps: number;
  width: number;
  height: number;
  model_id: string;
  file_path: string;
  generation_seconds: number | null;
  top_text: string;
  bottom_text: string;
  caption_layout: string;
  created_at: string;
}

export interface Candidate {
  id: number;
  person_id: string;
  seed: number;
  steps: number;
  width: number;
  height: number;
  style_preset: string;
  prompt: string;
  negative_prompt: string | null;
  model_id: string;
  file_path: string;
  generation_seconds: number | null;
  peak_memory_mb: number | null;
  is_confirmed: number;
  created_at: string;
}
