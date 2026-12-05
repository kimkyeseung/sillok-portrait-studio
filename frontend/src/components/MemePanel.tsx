import { useEffect, useMemo, useRef, useState } from "react";
import { api } from "../api";
import type { Figure, Meme, MemePresets } from "../types";

interface Props {
  figures: Figure[];
}

// Concrete, slightly absurd situations (often anachronisms) are what make it funny —
// a mood alone ("피곤한 사람") just produces a tired-looking portrait.
// `top`/`bottom` prefill matching captions as a starting point.
const SCENE_EXAMPLES: { label: string; scene: string; style: string; reaction: string; top: string; bottom: string }[] = [
  {
    label: "왕 vs 알림 999+",
    scene: "조선 임금이 용상에 앉아 스마트폰을 들여다보는데 화면에 읽지 않은 상소문 알림이 999개 넘게 쌓여 있다, 옆의 내관은 상소문 두루마리를 산더미처럼 들고 서 있다",
    style: "joseon_parody",
    reaction: "dead_inside",
    top: "휴가 복귀 첫날",
    bottom: "읽지 않은 상소 999+",
  },
  {
    label: "장군의 회식 탬버린",
    scene: "갑옷을 입은 조선 장군이 노래방에서 진지한 표정으로 탬버린을 미친 듯이 흔들고 있다, 부하 병사들은 박수를 치고 있다",
    style: "webtoon",
    reaction: "smug",
    top: "전쟁보다 무서운 것",
    bottom: "부장님 18번 나올 때",
  },
  {
    label: "과거시험 멘붕",
    scene: "과거 시험장에서 선비가 시험지를 받아 들고 머리를 감싸 쥐고 있다, 주변 선비들은 태연하게 붓을 놀리고 있다",
    style: "joseon_parody",
    reaction: "mental_breakdown",
    top: "어제 밤새 공부한 범위",
    bottom: "에서 하나도 안 나옴",
  },
  {
    label: "새벽 야식 CCTV",
    scene: "새벽 3시 어두운 부엌에서 냉장고 문을 열고 치킨 다리를 몰래 뜯고 있는 사람",
    style: "cctv",
    reaction: "panic",
    top: "다이어트 1일차",
    bottom: "새벽 3시 12분",
  },
  {
    label: "마지막 치킨 한 조각",
    scene: "식탁 위 마지막 남은 치킨 한 조각을 두고 두 사람이 젓가락을 동시에 뻗고 있다",
    style: "cinematic_drama",
    reaction: "furious",
    top: "",
    bottom: "인류 역사상 가장 치열했던 3초",
  },
  {
    label: "월요병 스톡사진",
    scene: "월요일 아침 사무실에서 직장인들이 모니터 앞에서 엄지를 치켜들고 과하게 웃고 있다",
    style: "stock_photo",
    reaction: "none",
    top: "월요일 출근한 우리 팀",
    bottom: "(눈은 안 웃고 있음)",
  },
];

/** Debounces a value so the live caption preview isn't re-rendered on every keystroke. */
function useDebounced<T>(value: T, ms: number): T {
  const [v, setV] = useState(value);
  useEffect(() => {
    const t = window.setTimeout(() => setV(value), ms);
    return () => window.clearTimeout(t);
  }, [value, ms]);
  return v;
}

export function MemePanel({ figures }: Props) {
  const [presets, setPresets] = useState<MemePresets | null>(null);
  const [scene, setScene] = useState("");
  const [stylePreset, setStylePreset] = useState("reaction_photo");
  const [reaction, setReaction] = useState("none");
  const [aspect, setAspect] = useState("portrait");
  const [figureQuery, setFigureQuery] = useState("");
  const [prompt, setPrompt] = useState("");
  const [promptDirty, setPromptDirty] = useState(false);
  const [count, setCount] = useState(2);
  const [fastPreview, setFastPreview] = useState(false);
  const [topText, setTopText] = useState("");
  const [bottomText, setBottomText] = useState("");
  const [layout, setLayout] = useState("classic");

  const [memes, setMemes] = useState<Meme[]>([]);
  const [generating, setGenerating] = useState(false);
  const [progress, setProgress] = useState("");
  const [error, setError] = useState<string | null>(null);
  const stopRequested = useRef(false);

  const [selectedId, setSelectedId] = useState<number | null>(null);

  const figureByName = useMemo(() => {
    const m = new Map<string, Figure>();
    for (const f of figures) m.set(f.name_ko, f);
    return m;
  }, [figures]);
  const selectedFigure = figureByName.get(figureQuery.trim()) ?? null;
  const figureNotFound = figureQuery.trim() !== "" && !selectedFigure;

  useEffect(() => {
    void (async () => {
      try {
        const p = await api.memePresets();
        setPresets(p);
        setStylePreset(p.defaults.style_preset);
        setAspect(p.defaults.aspect);
        setLayout(p.defaults.caption_layout);
        setReaction(p.defaults.reaction);
        setMemes(await api.listMemes());
      } catch (e) {
        setError(e instanceof Error ? e.message : String(e));
      }
    })();
  }, []);

  async function buildPrompt(): Promise<string | null> {
    try {
      const res = await api.memePromptPreview({
        scene,
        style_preset: stylePreset,
        reaction,
        person_id: selectedFigure?.id ?? null,
      });
      setPrompt(res.prompt);
      setPromptDirty(false);
      return res.prompt;
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
      return null;
    }
  }

  async function handleGenerate() {
    setError(null);
    // An untouched prompt is rebuilt from the current scene/style/figure so it never
    // silently goes stale; a hand-edited one is sent exactly as written.
    const p = promptDirty && prompt.trim() ? prompt : await buildPrompt();
    if (!p) return;
    setGenerating(true);
    stopRequested.current = false;
    try {
      for (let i = 0; i < count; i++) {
        if (stopRequested.current) break;
        setProgress(`${i + 1}/${count}장 생성 중...`);
        const m = await api.generateMeme({
          prompt: p,
          scene,
          style_preset: stylePreset,
          aspect,
          person_id: selectedFigure?.id ?? null,
          fast_preview: fastPreview,
          top_text: topText,
          bottom_text: bottomText,
          caption_layout: layout,
        });
        setMemes((prev) => [m, ...prev]);
        setSelectedId(m.id);
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setGenerating(false);
      setProgress("");
    }
  }

  const selected = memes.find((m) => m.id === selectedId) ?? null;

  return (
    <div className="meme-panel">
      <div className="meme-form">
        <h2>짤 모드</h2>
        <p className="hint">
          스레드용 짤방·밈 이미지를 만듭니다. 그림은 AI가, 글씨(캡션)는 생성 후 한글 폰트로 얹어서 나중에 몇 번이든
          고칠 수 있어요. 로컬에만 저장되며 Supabase에는 올라가지 않습니다.
        </p>

        <label>
          상황 설명 (그림에 들어갈 장면 — 한국어/영어 모두 가능)
          <textarea
            rows={3}
            value={scene}
            placeholder="구체적이고 살짝 말이 안 되는 상황일수록 웃깁니다. 예: 조선 임금이 스마트폰 알림 999+를 보고 있다"
            onChange={(e) => {
              setScene(e.target.value);
            }}
          />
        </label>
        <div className="scene-examples">
          <span className="hint">아이디어:</span>
          {SCENE_EXAMPLES.map((ex) => (
            <button
              key={ex.label}
              className="chip"
              type="button"
              title={ex.scene}
              onClick={() => {
                setScene(ex.scene);
                setStylePreset(ex.style);
                setReaction(ex.reaction);
                setTopText(ex.top);
                setBottomText(ex.bottom);
                setPromptDirty(false);
              }}
            >
              {ex.label}
            </button>
          ))}
        </div>

        <div className="controls-row">
          <label>
            스타일
            <select value={stylePreset} onChange={(e) => setStylePreset(e.target.value)}>
              {presets?.styles.map((s) => (
                <option key={s.value} value={s.value}>
                  {s.label}
                </option>
              ))}
            </select>
          </label>
          <label>
            리액션 (표정)
            <select value={reaction} onChange={(e) => setReaction(e.target.value)}>
              {presets?.reactions.map((r) => (
                <option key={r.value} value={r.value}>
                  {r.label}
                </option>
              ))}
            </select>
          </label>
          <label>
            비율
            <select value={aspect} onChange={(e) => setAspect(e.target.value)}>
              {presets?.aspects.map((a) => (
                <option key={a.value} value={a.value}>
                  {a.label}
                </option>
              ))}
            </select>
          </label>
          <label>
            등장 인물 (선택)
            <input
              list="meme-figures"
              value={figureQuery}
              placeholder="예: 세종대왕"
              onChange={(e) => setFigureQuery(e.target.value)}
            />
            <datalist id="meme-figures">
              {figures.map((f) => (
                <option key={f.id} value={f.name_ko} />
              ))}
            </datalist>
            {figureNotFound && <small className="error">목록에 없는 인물</small>}
            {selectedFigure && <small className="hint">시대 복식으로 등장</small>}
          </label>
        </div>

        <div className="prompt-block">
          <label>
            프롬프트 {promptDirty ? <small className="hint">(직접 수정됨 — 그대로 사용)</small> : <small className="hint">(생성 시 자동으로 다시 만듦)</small>}
            <textarea
              rows={4}
              value={prompt}
              placeholder="'프롬프트 만들기'를 누르거나 바로 생성하면 자동으로 채워집니다"
              onChange={(e) => {
                setPrompt(e.target.value);
                setPromptDirty(true);
              }}
            />
          </label>
          <button type="button" onClick={() => void buildPrompt()} disabled={figureNotFound}>
            프롬프트 만들기
          </button>
        </div>

        <fieldset className="caption-fieldset">
          <legend>캡션 (생성 후에도 수정 가능)</legend>
          <label>
            위 문구
            <input value={topText} onChange={(e) => setTopText(e.target.value)} placeholder="월요일 아침 9시의 나" />
          </label>
          <label>
            아래 문구
            <input value={bottomText} onChange={(e) => setBottomText(e.target.value)} placeholder="(퇴사 각)" />
          </label>
          <label>
            레이아웃
            <select value={layout} onChange={(e) => setLayout(e.target.value)}>
              {presets?.caption_layouts.map((l) => (
                <option key={l.value} value={l.value}>
                  {l.label}
                </option>
              ))}
            </select>
          </label>
        </fieldset>

        <div className="generate-block">
          <label>
            장 수
            <input type="number" min={1} max={8} value={count} onChange={(e) => setCount(Number(e.target.value))} />
          </label>
          <label className="checkbox-label">
            <input type="checkbox" checked={fastPreview} onChange={(e) => setFastPreview(e.target.checked)} />
            빠른 미리보기 (절반 크기)
          </label>
          <button
            className="primary"
            onClick={() => void handleGenerate()}
            disabled={generating || figureNotFound || (!scene.trim() && !selectedFigure && !prompt.trim())}
          >
            {generating ? progress : "짤 생성"}
          </button>
          {generating && (
            <button className="danger" onClick={() => (stopRequested.current = true)}>
              중단
            </button>
          )}
          {generating && <p className="hint">장당 약 2분(빠른 미리보기는 30~40초). 순차 생성합니다.</p>}
        </div>
        {error && <p className="error">{error}</p>}
      </div>

      <div className="meme-results">
        {selected ? (
          <MemeEditor
            key={selected.id}
            meme={selected}
            layouts={presets?.caption_layouts ?? []}
            onSaved={(m) => setMemes((prev) => prev.map((x) => (x.id === m.id ? m : x)))}
            onDeleted={(id) => {
              setMemes((prev) => prev.filter((x) => x.id !== id));
              setSelectedId(null);
            }}
          />
        ) : (
          <p className="placeholder">짤을 생성하거나 아래 목록에서 선택하세요.</p>
        )}

        <div className="meme-grid">
          {memes.map((m) => (
            <button
              key={m.id}
              className={`meme-thumb ${m.id === selectedId ? "selected" : ""}`}
              onClick={() => setSelectedId(m.id)}
              title={m.scene}
            >
              {/* captions passed explicitly so the URL (and thus the cached thumbnail) changes when they're re-saved */}
              <img
                src={api.memeRenderedUrl(m.id, {
                  top_text: m.top_text,
                  bottom_text: m.bottom_text,
                  layout: m.caption_layout,
                })}
                alt={m.scene}
                loading="lazy"
              />
            </button>
          ))}
        </div>
      </div>
    </div>
  );
}

interface EditorProps {
  meme: Meme;
  layouts: { value: string; label: string }[];
  onSaved: (m: Meme) => void;
  onDeleted: (id: number) => void;
}

function MemeEditor({ meme, layouts, onSaved, onDeleted }: EditorProps) {
  const [top, setTop] = useState(meme.top_text);
  const [bottom, setBottom] = useState(meme.bottom_text);
  const [layout, setLayout] = useState(meme.caption_layout);
  const [status, setStatus] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const live = useDebounced({ top_text: top, bottom_text: bottom, layout }, 350);
  const previewUrl = api.memeRenderedUrl(meme.id, live);
  const dirty = top !== meme.top_text || bottom !== meme.bottom_text || layout !== meme.caption_layout;

  async function save() {
    setError(null);
    try {
      const m = await api.updateMemeCaptions(meme.id, { top_text: top, bottom_text: bottom, caption_layout: layout });
      onSaved(m);
      setStatus("저장됨");
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }

  async function copyToClipboard() {
    setError(null);
    try {
      // Clipboard image writes need a Promise<Blob> inside ClipboardItem for Safari;
      // Chrome accepts it too. Lets the user paste straight into the Threads composer.
      const blob = fetch(api.memeRenderedUrl(meme.id, { top_text: top, bottom_text: bottom, layout })).then((r) =>
        r.blob(),
      );
      await navigator.clipboard.write([new ClipboardItem({ "image/png": blob })]);
      setStatus("클립보드에 복사됨 — 스레드 작성창에 붙여넣기 하세요");
    } catch (e) {
      setError(`복사 실패: ${e instanceof Error ? e.message : String(e)} — 다운로드를 이용하세요`);
    }
  }

  async function remove() {
    if (!window.confirm(`짤 #${meme.id}을 삭제할까요? 되돌릴 수 없습니다.`)) return;
    await api.deleteMeme(meme.id);
    onDeleted(meme.id);
  }

  return (
    <div className="meme-editor">
      <img className="meme-preview" src={previewUrl} alt={meme.scene} />
      <div className="meme-editor-controls">
        <p className="meta-line">
          #{meme.id} · {meme.width}×{meme.height} · seed {meme.seed}
          {meme.generation_seconds ? ` · ${meme.generation_seconds.toFixed(0)}s` : ""}
        </p>
        <label>
          위 문구
          <textarea rows={2} value={top} onChange={(e) => { setTop(e.target.value); setStatus(null); }} />
        </label>
        <label>
          아래 문구
          <textarea rows={2} value={bottom} onChange={(e) => { setBottom(e.target.value); setStatus(null); }} />
        </label>
        <label>
          레이아웃
          <select value={layout} onChange={(e) => { setLayout(e.target.value); setStatus(null); }}>
            {layouts.map((l) => (
              <option key={l.value} value={l.value}>
                {l.label}
              </option>
            ))}
          </select>
        </label>
        <div className="meme-actions">
          <button className="primary" onClick={() => void save()} disabled={!dirty}>
            캡션 저장
          </button>
          <button onClick={() => void copyToClipboard()}>이미지 복사</button>
          <a
            className="button-link"
            href={api.memeRenderedUrl(meme.id, { top_text: top, bottom_text: bottom, layout }, true)}
            download={`meme-${meme.id}.png`}
          >
            PNG 다운로드
          </a>
          <button className="danger" onClick={() => void remove()}>
            삭제
          </button>
        </div>
        {status && <p className="hint">{status}</p>}
        {error && <p className="error">{error}</p>}
        <details>
          <summary className="hint">사용한 프롬프트</summary>
          <p className="hint prompt-text">{meme.prompt}</p>
        </details>
      </div>
    </div>
  );
}
