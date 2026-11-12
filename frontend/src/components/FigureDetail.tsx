import { useEffect, useRef, useState } from "react";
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
  const [stylePreset, setStylePreset] = useState("joseon_portrait");
  const [prompt, setPrompt] = useState("");
  const [negativePrompt, setNegativePrompt] = useState("");
  const [negativeNote, setNegativeNote] = useState("");
  const [eraLabel, setEraLabel] = useState("");
  const [roleLabel, setRoleLabel] = useState("");
  const [previewLoading, setPreviewLoading] = useState(false);
  const [previewError, setPreviewError] = useState<string | null>(null);
  const [showNegative, setShowNegative] = useState(false);

  const [candidateCount, setCandidateCount] = useState(4);
  const [seedMode, setSeedMode] = useState<"random" | "fixed">("random");
  const [fixedSeedStart, setFixedSeedStart] = useState(1);
  const [fastPreview, setFastPreview] = useState(false);

  const [candidates, setCandidates] = useState<Candidate[]>([]);
  const [generating, setGenerating] = useState(false);
  const [generatingSeed, setGeneratingSeed] = useState<number | null>(null);
  const [generateError, setGenerateError] = useState<string | null>(null);
  const [regeneratingSeed, setRegeneratingSeed] = useState<number | null>(null);
  const stopRequested = useRef(false);

  useEffect(() => {
    setGender(figure.gender);
    void loadPreview(figure.id, figure.gender, stylePreset);
    void loadCandidates(figure.id);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [figure.id]);

  async function loadPreview(personId: string, g: Gender, style: string) {
    setPreviewLoading(true);
    setPreviewError(null);
    try {
      const res = await api.promptPreview(personId, { gender: g, style_preset: style });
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
    await loadPreview(figure.id, gender, stylePreset);
  }

  async function handleGenderChange(next: Gender) {
    setGender(next);
    await api.setOverrides(figure.id, { gender: next });
    onOverrideChange();
    await loadPreview(figure.id, next, stylePreset);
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
    stopRequested.current = false;
    const seeds = nextSeeds();
    const size = fastPreview ? 512 : 1024;
    try {
      for (const seed of seeds) {
        if (stopRequested.current) break;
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
      stopRequested.current = false;
    }
  }

  function handleStopGenerate() {
    stopRequested.current = true;
  }

  async function handleRegenerateAt1024(c: Candidate) {
    setRegeneratingSeed(c.seed);
    setGenerateError(null);
    try {
      await api.generateCandidate(figure.id, {
        prompt: c.prompt,
        negative_prompt: c.negative_prompt ?? undefined,
        style_preset: c.style_preset,
        seed: c.seed,
        steps: 9,
        width: 1024,
        height: 1024,
      });
      await loadCandidates(figure.id);
    } catch (e) {
      setGenerateError(e instanceof Error ? e.message : String(e));
    } finally {
      setRegeneratingSeed(null);
    }
  }

  async function handleDeleteCandidate(seed: number) {
    const ok = window.confirm(`seed ${seed} 후보를 삭제할까요? 되돌릴 수 없습니다.`);
    if (!ok) return;
    await api.deleteCandidate(figure.id, seed);
    await loadCandidates(figure.id);
  }

  const [publishing, setPublishing] = useState(false);
  const [publishResult, setPublishResult] = useState<string | null>(null);
  const [publishError, setPublishError] = useState<string | null>(null);
  const [confirmOverwrite, setConfirmOverwrite] = useState(false);
  const [undoing, setUndoing] = useState(false);
  const [undoResult, setUndoResult] = useState<string | null>(null);

  async function handlePublish() {
    if (figure.locked && !confirmOverwrite) return;
    const ok = window.confirm(
      figure.locked
        ? `${figure.name_ko}에는 이미 실제(AI 아닌) 이미지가 있습니다. 이 이미지를 AI 생성본으로 영구히 덮어씁니다. 운영 DB에 반영됩니다. 계속할까요?`
        : `${figure.name_ko}의 확정된 이미지를 Supabase Storage에 업로드하고 persons 테이블을 실제로 갱신합니다. 운영 DB에 반영됩니다. 계속할까요?`,
    );
    if (!ok) return;
    setPublishing(true);
    setPublishError(null);
    setPublishResult(null);
    setUndoResult(null);
    try {
      const res = await api.publish(figure.id, figure.locked);
      setPublishResult(res.thumbnail_url);
      onOverrideChange();
    } catch (e) {
      setPublishError(e instanceof Error ? e.message : String(e));
    } finally {
      setPublishing(false);
    }
  }

  async function handleUndoPublish() {
    const ok = window.confirm(`${figure.name_ko}의 게시를 취소하고 직전 이미지로 되돌립니다. 운영 DB에 반영됩니다. 계속할까요?`);
    if (!ok) return;
    setUndoing(true);
    setPublishError(null);
    try {
      const res = await api.undoPublish(figure.id);
      setUndoResult(res.restored_thumbnail_url ?? "(원래 이미지 없음 — null로 복원)");
      setPublishResult(null);
      onOverrideChange();
    } catch (e) {
      setPublishError(e instanceof Error ? e.message : String(e));
    } finally {
      setUndoing(false);
    }
  }

  async function handleConfirm(seed: number) {
    await api.confirmCandidate(figure.id, seed);
    await loadCandidates(figure.id);
    onOverrideChange();
  }

  async function handleUnconfirm() {
    await api.unconfirmCandidate(figure.id);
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

      {figure.has_existing_thumbnail && (
        <div className={`existing-image-banner ${figure.locked ? "locked" : ""}`}>
          <img src={figure.thumbnail ?? undefined} alt="기존 이미지" />
          <div>
            <p className="hint">
              {figure.locked
                ? "⚠ 실제(AI 아님) 이미지가 이미 있습니다. 게시하면 영구히 덮어씁니다."
                : "이미 AI 생성 이미지가 있습니다 (이 앱 또는 이전 파이프라인). 게시하면 덮어씁니다."}
            </p>
            {figure.generation_status === "confirmed" && figure.is_ai_generated && (
              <button onClick={() => void handleUndoPublish()} disabled={undoing}>
                {undoing ? "되돌리는 중..." : "직전 게시 되돌리기"}
              </button>
            )}
            {undoResult && <p className="hint">복원됨: {undoResult}</p>}
          </div>
        </div>
      )}

      <div className="controls-row">
        <label>
          성별 {figure.gender_is_override ? <small className="hint">(수동)</small> : <small className="hint">(자동)</small>}
          <select value={gender} onChange={(e) => void handleGenderChange(e.target.value as Gender)}>
            <option value="unknown">미지정</option>
            <option value="male">남성</option>
            <option value="female">여성</option>
          </select>
        </label>

        <label>
          스타일
          <select
            value={stylePreset}
            onChange={(e) => {
              setStylePreset(e.target.value);
              void loadPreview(figure.id, gender, e.target.value);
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
        <details open={showNegative} onToggle={(e) => setShowNegative((e.target as HTMLDetailsElement).open)}>
          <summary>네거티브 프롬프트 (현재 엔진에는 적용되지 않음 — 참고용)</summary>
          <textarea rows={2} value={negativePrompt} onChange={(e) => setNegativePrompt(e.target.value)} />
        </details>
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
        {generating && (
          <button className="danger" onClick={handleStopGenerate}>
            중단
          </button>
        )}
        {generating && <p className="hint">장당 약 2분 소요됩니다 (4bit, 1024×1024 기준). 순차 생성 중이며, 중단 시 현재 진행 중인 장 이후부터 멈춥니다.</p>}
        {generateError && <p className="error">{generateError}</p>}
      </div>

      <div className="candidate-grid">
        {candidates.map((c) => (
          <div key={c.seed} className={`candidate-card ${c.is_confirmed ? "confirmed" : ""}`}>
            <img src={api.candidateImageUrl(figure.id, c.seed)} alt={`seed ${c.seed}`} />
            <div className="candidate-meta">
              <span>seed {c.seed}</span>
              <span>
                {c.width}×{c.height}
              </span>
              {c.generation_seconds && <span>{c.generation_seconds.toFixed(0)}s</span>}
              {c.width < 1024 && (
                <button onClick={() => void handleRegenerateAt1024(c)} disabled={regeneratingSeed === c.seed}>
                  {regeneratingSeed === c.seed ? "재생성 중..." : "1024로 재생성"}
                </button>
              )}
              {c.is_confirmed ? (
                <>
                  <span className="confirmed-badge">확정됨</span>
                  <button onClick={() => void handleUnconfirm()}>확정 취소</button>
                </>
              ) : (
                <>
                  <button onClick={() => void handleConfirm(c.seed)}>확정</button>
                  <button onClick={() => void handleDeleteCandidate(c.seed)}>삭제</button>
                </>
              )}
            </div>
          </div>
        ))}
      </div>

      {candidates.some((c) => c.is_confirmed) && (
        <div className="publish-block">
          {figure.locked && (
            <label className="checkbox-label">
              <input
                type="checkbox"
                checked={confirmOverwrite}
                onChange={(e) => setConfirmOverwrite(e.target.checked)}
              />
              기존 실제 이미지를 덮어쓰는 것에 동의합니다
            </label>
          )}
          <button
            className="danger"
            onClick={() => void handlePublish()}
            disabled={publishing || (figure.locked && !confirmOverwrite)}
          >
            {publishing ? "반영 중..." : "Supabase에 반영 (운영 DB 쓰기)"}
          </button>
          {publishResult && <p className="hint">업로드 완료: {publishResult}</p>}
          {publishError && <p className="error">{publishError}</p>}
        </div>
      )}
    </div>
  );
}
