# Sillok Portrait Studio

Sillok(sillok.kr)의 사망한 역사 인물 노드에 들어갈 초상화 일러스트를 로컬 GPU(Apple Silicon, MLX/mflux)로
생성하고, 검수 후 승인한 이미지만 Supabase Storage에 업로드해 `persons` 테이블을 갱신하는 로컬 앱.

- `backend/` — Python + FastAPI + mflux(Z-Image Turbo) 추론 서버 겸 API
- `frontend/` — Vite + React + TypeScript UI (목록 → 생성 → 검수, 배치 모드)
- `backend/mcp_server.py` — Claude Desktop 등 MCP 클라이언트에서 UI 없이 직접 쓰는 MCP 서버

## 요구 사항

- **Apple Silicon Mac** (CUDA 없음, MLX/Metal 필요). M3 Pro / 18GB 통합 메모리에서 테스트·확정됨.
- macOS, Python 3.11+ (설치 시 arm64 네이티브 python이어야 함 — 아래 "Apple Silicon 주의" 참고)
- Node.js 20.19+ 또는 22.12+ / npm (Vite 8 요구사항)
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
git clone https://github.com/kimkyeseung/sillok-portrait-studio.git
cd sillok-portrait-studio/backend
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

프로젝트 루트에서 한 번에 실행(백엔드 + 프론트, 로그는 `[backend]`/`[frontend]` 접두어로 섞여 나옴, Ctrl+C 한 번에 둘 다 종료):

```bash
./dev.sh            # 이미 8000/5173에 떠 있는 서버는 그대로 재사용
./dev.sh --restart  # 떠 있는 서버를 내리고 새 코드로 다시 실행 (백엔드 코드 수정 후)
```

또는 두 개의 터미널에서 각각 실행한다.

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

## Claude Desktop에서 쓰기 (MCP 서버)

React UI 대신 Claude Desktop에서 대화로 바로 이 앱을 쓸 수 있다. `backend/mcp_server.py`가
FastAPI 백엔드(`app/main.py`)를 그대로 감싸는 MCP 서버다 — 실제 로직은 전부 백엔드에 있고, 이건 얇은
어댑터. **백엔드를 미리 띄워둘 필요 없음**: 첫 MCP 도구 호출 시 떠 있지 않으면 자동으로 백그라운드에서
띄우고(모델 캐시가 있으면 수 초, 없으면 README "실행" 절처럼 수 분) 기다린 뒤 진행한다.

### 설정

`~/Library/Application Support/Claude/claude_desktop_config.json`에 추가(`/path/to/sillok-portrait-studio`는 이 레포를 clone한 절대경로로 바꾼다):

```json
{
  "mcpServers": {
    "sillok-portrait-studio": {
      "command": "/path/to/sillok-portrait-studio/backend/venv/bin/python3",
      "args": ["/path/to/sillok-portrait-studio/backend/mcp_server.py"]
    }
  }
}
```

venv의 `python3`가 Rosetta(x86_64)로 실행되면 mflux/mlx가 깨지므로(README 상단 "Apple Silicon 주의"
참고), 위 `command`가 그대로 안 되면 `arch`를 끼워 넣는다:

```json
      "command": "/usr/bin/arch",
      "args": ["-arm64", "/path/to/sillok-portrait-studio/backend/venv/bin/python3", "/path/to/sillok-portrait-studio/backend/mcp_server.py"]
```

설정 후 Claude Desktop을 재시작하면 도구들이 잡힌다. `backend/.env`는 평소처럼 채워져 있어야 한다
(서버가 그 파일을 읽는 건 백엔드 프로세스이지, Claude Desktop이 아님).

### 제공하는 도구

`person` 인자는 전부 slug("sejong-daewang"), 한글/영문 이름, 또는 uuid 중 아무거나 받는다 — 미리
id를 찾아둘 필요 없음.

| 도구 | 설명 |
|---|---|
| `list_figures` | 생성 대상 목록(검색/상태 필터), 제외 사유 요약 |
| `set_figure_overrides` | 로컬 전용 티어(S/A/B)·성별 지정 |
| `preview_prompt` | 프롬프트 미리보기 (생성 없이) |
| `generate_candidate` | 후보 1장 생성 — **결과 이미지가 대화에 바로 표시됨**. 1024 기준 약 2분, `fast_preview=true`면 512로 약 30~40초 |
| `list_candidates` / `show_candidate_image` | 이미 생성된 후보 목록/이미지 재조회 |
| `confirm_candidate` | 로컬에서만 확정(되돌릴 수 있음) |
| `publish_candidate` | **운영 Supabase에 실제로 씀** — Storage 업로드 + `persons`/`portrait_generations` 갱신. 항상 사람 승인 후에만 호출하도록 지시문에 못박아둠 |
| `populate_batch_queue` / `start_batch_run` / `request_stop_batch` / `get_batch_status` | 배치 모드 제어 |
| `generate_meme` / `set_meme_captions` / `list_memes` | 짤 모드 — 캡션이 얹힌 짤 이미지를 대화에 바로 표시. 로컬 전용 |

### 직접 테스트 (Claude Desktop 없이)

```bash
cd backend
arch -arm64 venv/bin/python3 scripts/test_mcp_server.py
```

실제 MCP 프로토콜(stdio)로 서버를 띄우고 `list_tools` + `list_figures` 호출까지 확인한다.

## 짤 모드 (스레드용 밈/짤방)

UI 상단의 **짤 모드** 탭(또는 MCP `generate_meme`). 같은 엔진·같은 생성 잠금을 쓰므로 배치/초상화 생성 중에는 409로 거절된다.

- **상황 설명**: 그림에 들어갈 장면(한국어/영어). 농담 문구는 여기가 아니라 캡션에 쓴다 — 모델에는 "글자 없음"을 지시하고,
  캡션은 생성 후 Pillow로 시스템 한글 폰트(Apple SD Gothic Neo Bold)를 얹는다. Z-Image는 한글 글자를 제대로 못 그리고,
  이렇게 하면 문구를 바꿀 때 재생성(약 2분)이 필요 없다. 폰트는 `.env`의 `MEME_FONT_PATH`로 바꿀 수 있다.
- **스타일**: 리액션 사진 / 개그 웹툰 컷 / 조선 풍속화 패러디 / 과몰입 영화 스틸 / 어색한 스톡 사진 / CCTV 포착 /
  대충 그린 낙서 / 귀여운 이모티콘
  (MCP 값: `reaction_photo`, `webtoon`, `joseon_parody`, `cinematic_drama`, `stock_photo`, `cctv`, `crude_doodle`, `cute_chibi`)
- **표정**: (자동) / 멘붕 / 현타 / 킹받음 / 의기양양 / 당황 / 해탈 / 오열 / 의심 — 웃긴 정도를 가장 크게 좌우하는 옵션.
  (MCP 값: `none`, `mental_breakdown`, `dead_inside`, `furious`, `smug`, `panic`, `enlightened`, `sobbing`, `suspicious`)
  막연한 기분보다 구체적이고 살짝 황당한 상황(예: 999+ 안 읽은 알림 앞의 조선 임금)이 잘 나온다.
- **비율**: 4:5(스레드 피드, 기본) / 1:1 / 9:16 / 16:9 — 모두 약 1MP 이하라 18GB 맥에서도 1024² 초상화와 같은 부담
- **등장 인물(선택)**: Sillok 인물을 고르면 초상화와 같은 시대 복식 묘사가 붙는다. 초상화와 같은 대상 필터(생존 인물 등 제외)가 적용된다.
- **캡션 레이아웃**: 클래식(흰 글씨+검은 테두리) / 상단 흰 띠(트윗 캡처풍) / 하단 검은 띠(자막풍). 생성 후 편집기에서 실시간 미리보기로 고치고
  저장·PNG 다운로드·클립보드 복사(스레드 작성창에 바로 붙여넣기) 가능.
- 저장 위치: `output/_memes/{id}.png`(원본), `{id}_captioned.png`(캡션 버전), 메타데이터는 로컬 SQLite `memes` 테이블. **Supabase에는 절대 쓰지 않는다.**

## .env 설정값

`backend/.env.example` 참고. 핵심 값:

| 변수 | 설명 |
|---|---|
| `SUPABASE_URL` / `SUPABASE_SERVICE_ROLE_KEY` | sillok Supabase 프로젝트, service role 키 |
| `MFLUX_QUANTIZE` | `4`(기본, 안정적) 또는 `8`(스펙 원래 기본값 — 18GB 맥에서는 메모리 부족으로 크래시 확인됨) |
| `MFLUX_MODEL_PATH` | `MFLUX_QUANTIZE=4`일 때만 사용, 기본값 `filipstrand/Z-Image-Turbo-mflux-4bit` |
| `BATCH_CAFFEINATE` | `1`이면 배치 모드 실행 중 `caffeinate -i`로 맥 잠자기 방지 |
| `MEME_FONT_PATH` | 짤 캡션용 한글 폰트 파일 경로(선택). 비우면 시스템 Apple SD Gothic Neo 등을 자동 탐색하고, 못 찾으면 짤 생성이 에러로 멈춘다 |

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
