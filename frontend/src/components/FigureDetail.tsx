import { useEffect, useState } from "react";
import { api } from "../api";
import type { Candidate, Figure, Gender } from "../types";

interface Props {
  figure: Figure;
  onOverrideChange: () => void;
}

const STYLE_PRESETS = [
  { value: "joseon_portrait", label: "조선 초상화풍 (기본값)" },
  { value: "editorial", label: "현대 에디토리얼 일러스트" },
];

export function FigureDetail({ figure, onOverrideChange }: Props) {
  const [gender, setGender] = useState<Gender>(figure.gender);
  const [socialClass, setSocialClass] = useState("noble");
  const [stylePreset, setStylePreset] = useState("joseon_portrait");
  const [prompt, setPrompt] = useState("");
  const [negativePrompt, setNegativePrompt] = useState("");
  const [negativeNote, setNegativeNote] = useState("");
  const [eraLabel, setEraLabel] = useState("");
  const [roleLabel, setRoleLabel] = useState("");
  const [previewLoading, setPreviewLoading] = useState(false);
  const [previewError, setPreviewError] = useState<string | null>(null);

  const [candidateCount, setCandidateCount] = useState(4);
  const [seedMode, setSeedMode] = useState<"random" | "fixed">("random");
  const [fixedSeedStart, setFixedSeedStart] = useState(1);
  const [fastPreview, setFastPreview] = useState(false);

  const [candidates, setCandidates] = useState<Candidate[]>([]);
  const [generating, setGenerating] = useState(false);
  const [generatingSeed, setGeneratingSeed] = useState<number | null>(null);
  const [generateError, setGenerateError] = useState<string | null>(null);

  useEffect(() => {
    setGender(figure.gender);
    void loadPreview(figure.id, figure.gender, stylePreset, socialClass);
    void loadCandidates(figure.id);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [figure.id]);

  async function loadPreview(personId: string, g: Gender, style: string, sc: string) {
    setPreviewLoading(true);
    setPreviewError(null);
    try {
      const res = await api.promptPreview(personId, { gender: g, social_class: sc, style_preset: style });
      setPrompt(res.prompt);
      setNegativePrompt(res.negative_prompt);
      setNegativeNote(res.negative_prompt_note);
      setEraLabel(res.era_label);
      setRoleLabel(res.role_label);
    } catch (e) {
      setPreviewError(e instanceof Error ? e.message : String(e));
    } finally {
      setPreviewLoading(false);
    }
  }

  async function loadCandidates(personId: string) {
    const res = await api.listCandidates(personId);
    setCandidates(res);
  }

  async function handleRebuildPrompt() {
    await loadPreview(figure.id, gender, stylePreset, socialClass);
  }

  async function handleGenderChange(next: Gender) {
    setGender(next);
    await api.setOverrides(figure.id, { gender: next });
    onOverrideChange();
    await loadPreview(figure.id, next, stylePreset, socialClass);
  }

  async function handleTierChange(next: Figure["tier"]) {
    await api.setOverrides(figure.id, { tier: next });
    onOverrideChange();
  }

  function nextSeeds(): number[] {
    if (seedMode === "fixed") {
      return Array.from({ length: candidateCount }, (_, i) => fixedSeedStart + i);
    }
    return Array.from({ length: candidateCount }, () => Math.floor(Math.random() * 1_000_000_000));
  }

  async function handleGenerate() {
    setGenerating(true);
    setGenerateError(null);
    const seeds = nextSeeds();
    const size = fastPreview ? 512 : 1024;
    try {
      for (const seed of seeds) {
        setGeneratingSeed(seed);
        await api.generateCandidate(figure.id, {
          prompt,
          negative_prompt: negativePrompt,
          style_preset: stylePreset,
          seed,
          steps: 9,
          width: size,
          height: size,
        });
        await loadCandidates(figure.id);
      }
    } catch (e) {
      setGenerateError(e instanceof Error ? e.message : String(e));
    } finally {
      setGenerating(false);
      setGeneratingSeed(null);
    }
  }

  const [publishing, setPublishing] = useState(false);
  const [publishResult, setPublishResult] = useState<string | null>(null);
  const [publishError, setPublishError] = useState<string | null>(null);

  async function handlePublish() {
    const ok = window.confirm(
      `${figure.name_ko}의 확정된 이미지를 Supabase Storage에 업로드하고 persons 테이블을 실제로 갱신합니다. 운영 DB에 반영됩니다. 계속할까요?`,
    );
    if (!ok) return;
    setPublishing(true);
    setPublishError(null);
    setPublishResult(null);
    try {
      const res = await api.publish(figure.id);
      setPublishResult(res.thumbnail_url);
    } catch (e) {
      setPublishError(e instanceof Error ? e.message : String(e));
    } finally {
      setPublishing(false);
    }
  }

  async function handleConfirm(seed: number) {
    await api.confirmCandidate(figure.id, seed);
    await loadCandidates(figure.id);
    onOverrideChange();
  }

  return (
    <div className="figure-detail">
      <h2>
        {figure.name_ko} <small>{figure.name_en}</small>
      </h2>
      <p className="meta-line">
        {figure.birth_year ?? "?"}–{figure.death_year} · {eraLabel || "..."} · {roleLabel || "..."}
      </p>

      <div className="controls-row">
        <label>
          성별
          <select value={gender} onChange={(e) => void handleGenderChange(e.target.value as Gender)}>
            <option value="unknown">미지정</option>
            <option value="male">남성</option>
            <option value="female">여성</option>
          </select>
        </label>

        {gender === "female" && (
          <label>
            신분
            <select
              value={socialClass}
              onChange={(e) => {
                setSocialClass(e.target.value);
                void loadPreview(figure.id, gender, stylePreset, e.target.value);
              }}
            >
              <option value="palace">궁중</option>
              <option value="noble">양반</option>
              <option value="commoner">평민</option>
            </select>
          </label>
        )}

        <label>
          스타일
          <select
            value={stylePreset}
            onChange={(e) => {
              setStylePreset(e.target.value);
              void loadPreview(figure.id, gender, e.target.value, socialClass);
            }}
          >
            {STYLE_PRESETS.map((s) => (
              <option key={s.value} value={s.value}>
                {s.label}
              </option>
            ))}
          </select>
        </label>

        <label>
          티어
          <select value={figure.tier} onChange={(e) => void handleTierChange(e.target.value as Figure["tier"])}>
            <option value="S">S</option>
            <option value="A">A</option>
            <option value="B">B</option>
          </select>
        </label>
      </div>

      <div className="prompt-block">
        <label>
          프롬프트 (수정 가능)
          <textarea rows={5} value={prompt} onChange={(e) => setPrompt(e.target.value)} />
        </label>
        <label>
          네거티브 프롬프트
          <textarea rows={2} value={negativePrompt} onChange={(e) => setNegativePrompt(e.target.value)} />
        </label>
        {negativeNote && <p className="hint">{negativeNote}</p>}
        <button onClick={() => void handleRebuildPrompt()} disabled={previewLoading}>
          프리셋으로 다시 만들기
        </button>
        {previewError && <p className="error">{previewError}</p>}
      </div>

      <div className="generate-block">
        <label>
          후보 수
          <input
            type="number"
            min={1}
            max={12}
            value={candidateCount}
            onChange={(e) => setCandidateCount(Number(e.target.value))}
          />
        </label>
        <label>
          시드
          <select value={seedMode} onChange={(e) => setSeedMode(e.target.value as "random" | "fixed")}>
            <option value="random">랜덤</option>
            <option value="fixed">고정 (연속값)</option>
          </select>
        </label>
        {seedMode === "fixed" && (
          <label>
            시작 시드
            <input
              type="number"
              value={fixedSeedStart}
              onChange={(e) => setFixedSeedStart(Number(e.target.value))}
            />
          </label>
        )}
        <label className="checkbox-label">
          <input type="checkbox" checked={fastPreview} onChange={(e) => setFastPreview(e.target.checked)} />
          빠른 미리보기 (512×512)
        </label>
        <button className="primary" onClick={() => void handleGenerate()} disabled={generating || !prompt}>
          {generating ? `생성 중... (seed ${generatingSeed})` : "후보 생성"}
        </button>
        {generating && <p className="hint">장당 약 2분 소요됩니다 (4bit, 1024×1024 기준). 순차 생성 중입니다.</p>}
        {generateError && <p className="error">{generateError}</p>}
      </div>

      <div className="candidate-grid">
        {candidates.map((c) => (
          <div key={c.seed} className={`candidate-card ${c.is_confirmed ? "confirmed" : ""}`}>
            <img src={api.candidateImageUrl(figure.id, c.seed)} alt={`seed ${c.seed}`} />
            <div className="candidate-meta">
              <span>seed {c.seed}</span>
              <span>{c.width}×{c.height}</span>
              {c.generation_seconds && <span>{c.generation_seconds.toFixed(0)}s</span>}
              {c.is_confirmed ? (
                <span className="confirmed-badge">확정됨</span>
              ) : (
                <button onClick={() => void handleConfirm(c.seed)}>확정</button>
              )}
            </div>
          </div>
        ))}
      </div>

      {candidates.some((c) => c.is_confirmed) && (
        <div className="publish-block">
          <button className="danger" onClick={() => void handlePublish()} disabled={publishing}>
            {publishing ? "반영 중..." : "Supabase에 반영 (운영 DB 쓰기)"}
          </button>
          {publishResult && <p className="hint">업로드 완료: {publishResult}</p>}
          {publishError && <p className="error">{publishError}</p>}
        </div>
      )}
    </div>
  );
}
