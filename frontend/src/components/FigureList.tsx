import { useMemo, useState } from "react";
import type { ExcludedFigure, Figure, GenerationStatus, Tier } from "../types";

const STATUS_LABEL: Record<GenerationStatus, string> = {
  not_started: "미생성",
  has_candidates: "후보 있음",
  confirmed: "확정",
};

interface Props {
  figures: Figure[];
  excluded: ExcludedFigure[];
  onSelect: (figure: Figure) => void;
  selectedId: string | null;
}

export function FigureList({ figures, excluded, onSelect, selectedId }: Props) {
  const [search, setSearch] = useState("");
  const [eraFilter, setEraFilter] = useState<string>("all");
  const [tierFilter, setTierFilter] = useState<Tier | "all">("all");
  const [statusFilter, setStatusFilter] = useState<GenerationStatus | "all">("all");
  const [showExcluded, setShowExcluded] = useState(false);

  const eraOptions = useMemo(() => {
    const set = new Set<string>();
    figures.forEach((f) => f.era_tags.forEach((e) => set.add(e)));
    return Array.from(set).sort();
  }, [figures]);

  const filtered = figures.filter((f) => {
    if (search && !f.name_ko.includes(search) && !(f.name_en ?? "").toLowerCase().includes(search.toLowerCase())) {
      return false;
    }
    if (eraFilter !== "all" && !f.era_tags.includes(eraFilter)) return false;
    if (tierFilter !== "all" && f.tier !== tierFilter) return false;
    if (statusFilter !== "all" && f.generation_status !== statusFilter) return false;
    return true;
  });

  return (
    <div className="figure-list">
      <div className="filters">
        <input
          placeholder="이름 검색..."
          value={search}
          onChange={(e) => setSearch(e.target.value)}
        />
        <select value={eraFilter} onChange={(e) => setEraFilter(e.target.value)}>
          <option value="all">전체 시대</option>
          {eraOptions.map((e) => (
            <option key={e} value={e}>
              {e}
            </option>
          ))}
        </select>
        <select value={tierFilter} onChange={(e) => setTierFilter(e.target.value as Tier | "all")}>
          <option value="all">전체 티어</option>
          <option value="S">S</option>
          <option value="A">A</option>
          <option value="B">B</option>
        </select>
        <select value={statusFilter} onChange={(e) => setStatusFilter(e.target.value as GenerationStatus | "all")}>
          <option value="all">전체 상태</option>
          <option value="not_started">미생성</option>
          <option value="has_candidates">후보 있음</option>
          <option value="confirmed">확정</option>
        </select>
      </div>

      <p className="count-line">
        대상 {filtered.length} / {figures.length}명 (제외 {excluded.length}명)
      </p>

      <ul className="figure-rows">
        {filtered.map((f) => (
          <li
            key={f.id}
            className={`figure-row ${f.id === selectedId ? "selected" : ""}`}
            onClick={() => onSelect(f)}
          >
            <span className={`tier-badge tier-${f.tier}`}>{f.tier}</span>
            <span className="name">
              {f.name_ko} <small>{f.name_en}</small>
            </span>
            <span className="years">
              {f.birth_year ?? "?"}–{f.death_year}
            </span>
            <span className={`status-badge status-${f.generation_status}`}>
              {STATUS_LABEL[f.generation_status]}
            </span>
            {f.has_existing_thumbnail && <span className="existing-badge">기존 이미지 있음</span>}
          </li>
        ))}
      </ul>

      <button className="link-button" onClick={() => setShowExcluded((v) => !v)}>
        {showExcluded ? "제외된 인물 숨기기" : `제외된 인물 보기 (${excluded.length})`}
      </button>
      {showExcluded && (
        <ul className="excluded-rows">
          {excluded.map((e) => (
            <li key={e.id}>
              <strong>{e.name_ko}</strong> — {e.reasons.join(", ")}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
