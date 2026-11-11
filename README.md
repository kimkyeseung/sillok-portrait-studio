# Sillok Portrait Studio

Sillok(sillok.kr)의 사망한 역사 인물 노드에 들어갈 초상화 일러스트를 로컬 GPU(Apple Silicon, MLX/mflux)로
생성하고, 검수 후 승인한 이미지만 Supabase Storage에 업로드해 `persons` 테이블을 갱신하는 로컬 앱.

- `backend/` — Python + FastAPI + mflux(Z-Image Turbo) 추론 서버 겸 API
- `frontend/` — Vite + React + TypeScript UI (목록 → 생성 → 검수, 배치 모드)

## 요구 사항

- **Apple Silicon Mac** (CUDA 없음, MLX/Metal 필요). M3 Pro / 18GB 통합 메모리에서 테스트·확정됨.
- macOS, Python 3.11+ (설치 시 arm64 네이티브 python이어야 함 — 아래 "Apple Silicon 주의" 참고)
- Node.js 18+ / npm
- Sillok Supabase 프로젝트의 **service role key** (운영 DB, 읽기+쓰기 권한)

### Apple Silicon 주의 (중요)

터미널/쉘이 Rosetta(x86_64)로 실행되고 있으면 `mlx`(mflux의 의존성)가 설치되지 않거나 느리게 동작합니다.
모든 Python 실행 앞에 `arch -arm64`를 붙여 네이티브 arm64로 강제하세요. 아래 설치·실행 명령에 이미 반영되어 있습니다.

```bash
# 확인: arm64가 나와야 함
arch -arm64 python3 -c "import platform; print(platform.machine())"
```

### 디스크 공간

Z-Image Turbo 가중치는 수십 GB 단위입니다. 기본값인 4비트 사전양자화 모델(`filipstrand/Z-Image-Turbo-mflux-4bit`)은
약 3~5GB 다운로드로 가볍지만, `MFLUX_QUANTIZE=8`(공식 8비트 온더플라이)로 바꾸면 15~20GB 이상을 다운로드합니다.
첫 실행 전 여유 공간을 확인하세요(`df -h`).

## 설치

```bash
cd backend
arch -arm64 python3 -m venv venv
arch -arm64 venv/bin/python3 -m pip install -r requirements.txt

cp .env.example .env
# .env를 열어 SUPABASE_SERVICE_ROLE_KEY를 채워 넣는다 (Supabase 대시보드 → Project Settings → API).
# SUPABASE_URL은 기본값(https://ffsmxhzsmgyesysfgsyc.supabase.co)을 그대로 쓰면 됨.

cd ../frontend
npm install
```

### Supabase 마이그레이션 (최초 1회, 운영 DB에 직접 반영)

`backend/migrations/0001_portrait_generations.sql`을 Supabase SQL editor(또는 `psql`)로 직접 실행한다.
`persons.is_ai_generated` 컬럼과 `portrait_generations` 메타데이터 테이블을 추가한다. 이 레포는 이 SQL을
자동으로 실행하지 않는다 — 운영 DB이므로 항상 내용을 확인한 뒤 수동으로 적용할 것.

## 실행

두 개의 터미널에서 각각 실행한다.

```bash
# 터미널 1 — 백엔드 (최초 실행 시 모델 다운로드로 수 분 소요, 진행률이 콘솔에 표시됨)
cd backend
arch -arm64 venv/bin/python3 -m uvicorn app.main:app --host 127.0.0.1 --port 8000

# 터미널 2 — 프론트엔드
cd frontend
npm run dev
```

브라우저에서 `http://127.0.0.1:5173` 접속. (프론트엔드는 `/api/*` 요청을 백엔드 8000 포트로 프록시한다.)

### 최소 동작 확인 (mflux 단독)

```bash
cd backend
arch -arm64 venv/bin/python3 scripts/smoke_test.py "a puffin standing on a cliff"
```

`output/_smoke_test/`에 이미지가 저장되고, 생성 시간·peak MLX 메모리가 콘솔에 출력된다.

## .env 설정값

`backend/.env.example` 참고. 핵심 값:

| 변수 | 설명 |
|---|---|
| `SUPABASE_URL` / `SUPABASE_SERVICE_ROLE_KEY` | sillok Supabase 프로젝트, service role 키 |
| `MFLUX_QUANTIZE` | `4`(기본, 안정적) 또는 `8`(스펙 원래 기본값 — 18GB 맥에서는 메모리 부족으로 크래시 확인됨) |
| `MFLUX_MODEL_PATH` | `MFLUX_QUANTIZE=4`일 때만 사용, 기본값 `filipstrand/Z-Image-Turbo-mflux-4bit` |
| `BATCH_CAFFEINATE` | `1`이면 배치 모드 실행 중 `caffeinate -i`로 맥 잠자기 방지 |

## 생성 대상 필터

사망한 역사 인물만 대상으로 한다. 다음 중 하나라도 해당하면 제외되고, 수동으로도 생성 대상에 추가할 수 없다:

- `is_alive = true` (생존 인물)
- `death_year`가 없음 (미조사 또는 생존 가능성)
- FIELD 태그 `연예인/아이돌`(현대 대중문화 인물 — K-pop 등)
- `is_published = false`
- GROUP 노드는 애초에 `persons` 테이블에 없어 대상 자체가 아님(별도 `nodes` 테이블)

## 알려진 제약 (실행하며 확인된 것들)

- **4비트가 기본값**: 스펙은 8비트를 기본으로 가정했지만, 이 앱을 테스트한 M3 Pro/18GB 환경에서 8비트
  온더플라이 양자화는 1024×1024에서 Metal GPU 타임아웃으로 크래시했고 512×512에서도 메모리 고갈로
  스왑에 빠졌다. 메모리가 더 넉넉한 환경이라면 `.env`에서 `MFLUX_QUANTIZE=8`로 바꿔 시도해도 된다.
- **네거티브 프롬프트는 실제로 적용되지 않음**: Z-Image Turbo는 CFG가 꺼진 distilled 모델이라 mflux가
  `negative_prompt`를 아예 인코딩하지 않는다(mflux 자체가 문서화한 동작). 메타데이터로는 저장되지만
  생성 결과에 영향을 주는 건 포지티브 프롬프트 끝에 붙은 "no text, no watermark..." 구문뿐이다.
- **1회에 1장씩만 생성**: 병렬 생성 없음(스펙 요구사항이자 메모리 제약). 생성 중에는 서버가 다른 모든
  HTTP 요청도 처리하지 못한다(MLX 호출에 await 지점이 없어 이벤트 루프가 완전히 막힘). 배치 모드의
  "중단" 버튼도 같은 이유로, 생성 중인 이미지가 끝날 때까지(최대 약 2~3분) 반영되지 않는다 — 다음
  이미지로 넘어가기 전에 멈추는 것이지, 생성 도중에 끊는 기능은 아니다.
- **티어(S/A/B)와 성별은 Supabase에 없는 필드**: 운영 DB 스키마를 바꾸지 않기 위해 이 앱의 로컬
  SQLite(`data/queue.db`)에서만 관리한다. 인물 목록에서 티어를 바꾸거나 상세 화면에서 성별을 지정해도
  Supabase에는 전혀 반영되지 않는다.

## 데이터 흐름

- 후보 이미지: `./output/{person_id}/{seed}.png` (확정 여부와 무관하게 전부 보관)
- 생성 큐/상태: `./data/queue.db` (SQLite, 앱 재시작 후에도 이어감)
- 확정만: 로컬 SQLite에 `is_confirmed=1` 표시, Supabase에는 아직 안 씀
- **발행(`POST /figures/{id}/publish`)**: 확정된 이미지를 1024 WebP + 256 썸네일로 변환해
  `persons` Storage 버킷에 업로드(`{id}/ai-portrait.webp`, `{id}/ai-portrait-thumb.webp`),
  `persons.thumbnail`/`is_ai_generated` 갱신, `portrait_generations`에 메타데이터 1행 추가.
  **운영 DB에 실제로 쓰는 유일한 동작**이므로 UI에서도 별도 확인 다이얼로그를 거친다.
