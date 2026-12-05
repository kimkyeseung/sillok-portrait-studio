import { useCallback, useEffect, useState } from "react";
import "./App.css";
import { api } from "./api";
import { BatchPanel } from "./components/BatchPanel";
import { FigureDetail } from "./components/FigureDetail";
import { FigureList } from "./components/FigureList";
import { MemePanel } from "./components/MemePanel";
import type { Figure, FiguresResponse } from "./types";

type Tab = "studio" | "batch" | "meme";

function App() {
  const [tab, setTab] = useState<Tab>("studio");
  const [data, setData] = useState<FiguresResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [selected, setSelected] = useState<Figure | null>(null);

  const refresh = useCallback(async () => {
    try {
      const res = await api.listFigures();
      setData(res);
      setSelected((prev) => (prev ? res.eligible.find((f) => f.id === prev.id) ?? prev : prev));
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }, []);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  return (
    <div className="app-layout">
      <header>
        <h1>Sillok Portrait Studio</h1>
        <nav className="tabs">
          <button className={tab === "studio" ? "active" : ""} onClick={() => setTab("studio")}>
            스튜디오
          </button>
          <button className={tab === "batch" ? "active" : ""} onClick={() => setTab("batch")}>
            배치 모드
          </button>
          <button className={tab === "meme" ? "active" : ""} onClick={() => setTab("meme")}>
            짤 모드
          </button>
        </nav>
      </header>
      {error && <p className="error">백엔드 연결 실패: {error}</p>}

      {tab === "batch" && <BatchPanel />}

      {tab === "meme" && <MemePanel figures={data?.eligible ?? []} />}

      {tab === "studio" && (
        <>
          {!data && !error && <p>불러오는 중...</p>}
          {data && (
            <div className="main-grid">
              <FigureList
                figures={data.eligible}
                excluded={data.excluded}
                onSelect={setSelected}
                selectedId={selected?.id ?? null}
              />
              <div className="detail-pane">
                {selected ? (
                  <FigureDetail key={selected.id} figure={selected} onOverrideChange={() => void refresh()} />
                ) : (
                  <p className="placeholder">왼쪽 목록에서 인물을 선택하세요.</p>
                )}
              </div>
            </div>
          )}
        </>
      )}
    </div>
  );
}

export default App;
