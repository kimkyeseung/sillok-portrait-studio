import { useEffect, useRef, useState } from "react";

interface BatchStatus {
  running: boolean;
  current_person_id: string | null;
  current_slug: string | null;
  processed_this_run: number;
  errored_this_run: number;
  last_error: string | null;
  recent_history: string[];
  queue_counts: Record<string, number>;
}

async function postJson<T>(path: string): Promise<T> {
  const res = await fetch(`/api${path}`, { method: "POST" });
  if (!res.ok) throw new Error((await res.json().catch(() => ({})))?.detail ?? res.statusText);
  return res.json() as Promise<T>;
}

async function getJson<T>(path: string): Promise<T> {
  const res = await fetch(`/api${path}`);
  if (!res.ok) throw new Error(res.statusText);
  return res.json() as Promise<T>;
}

export function BatchPanel() {
  const [status, setStatus] = useState<BatchStatus | null>(null);
  const [error, setError] = useState<string | null>(null);
  const pollRef = useRef<number | null>(null);

  async function refresh() {
    try {
      setStatus(await getJson<BatchStatus>("/batch/status"));
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }

  useEffect(() => {
    void refresh();
    pollRef.current = window.setInterval(() => void refresh(), 5000);
    return () => {
      if (pollRef.current) window.clearInterval(pollRef.current);
    };
  }, []);

  async function handlePopulate() {
    setError(null);
    try {
      await postJson("/batch/populate");
      await refresh();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }

  async function handleStart() {
    setError(null);
    try {
      await postJson("/batch/start");
      await refresh();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }

  async function handleStop() {
    await postJson("/batch/stop");
    await refresh();
  }

  return (
    <div className="batch-panel">
      <h2>배치 모드</h2>
      <p className="hint">
        대상 전체를 티어(S→A→B) 순으로 큐에 넣고 순차 생성합니다. 장당 약 2분(4bit, 1024×1024 기준) —
        밤새 돌리는 용도입니다. 중단은 현재 생성 중인 인물이 끝난 뒤 멈춥니다.
      </p>
      <div className="batch-controls">
        <button onClick={() => void handlePopulate()} disabled={status?.running}>
          큐 채우기
        </button>
        <button className="primary" onClick={() => void handleStart()} disabled={status?.running}>
          시작
        </button>
        <button className="danger" onClick={() => void handleStop()} disabled={!status?.running}>
          중단
        </button>
      </div>
      {error && <p className="error">{error}</p>}
      {status && (
        <div className="batch-status">
          <p>
            상태: <strong>{status.running ? "실행 중" : "중지됨"}</strong>
            {status.running && status.current_slug && <> — 현재: {status.current_slug}</>}
          </p>
          <p>이번 실행: 완료 {status.processed_this_run} / 오류 {status.errored_this_run}</p>
          <p>
            큐: {Object.entries(status.queue_counts)
              .map(([k, v]) => `${k} ${v}`)
              .join(", ") || "비어있음"}
          </p>
          {status.last_error && <p className="error">마지막 오류: {status.last_error}</p>}
          <ul className="batch-history">
            {status.recent_history
              .slice()
              .reverse()
              .map((line, i) => (
                <li key={i}>{line}</li>
              ))}
          </ul>
        </div>
      )}
    </div>
  );
}
