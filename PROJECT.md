# SolarAuction — 공매·경매 태양광 부지 알림 (프로젝트 인계 문서)

작성 2026-12-07. 이 문서 하나로 전체 구조·운영 방법·주의할 점을 파악할 수 있게 정리했다.
비밀값(키·토큰·비밀번호)은 여기 적지 않는다. 모두 `API_key.env`(PC), `ftp.env`(PC), 서버 `.env.php`에만 있다.

---

## 1. 무엇을 하는가

온비드 공매 + 법원경매에서 **지정한 시군의 신규 부동산 물건**을 2시간마다 모아,
태양광 발전소 부지로 쓸 만한 것만 골라 **텔레그램·카카오톡으로 알림**을 보내고 웹 대시보드에 보여 준다.

태양광 판정 순서 (토지·공장·창고 등 대상 물건만):

| 단계 | 내용 | 데이터 출처 |
|---|---|---|
| A. 계통 | 주소의 변전소·주변압기·배전선로 여유용량(kW). 기준 `SOLAR_MIN_KW`(100) 이상 통과, `SOLAR_GOOD_KW`(300) 이상은 "300kW+" | 한전 전력데이터 개방포털 분산전원연계정보 API |
| C. 용도지역 | 토지만. 주거·상업 등 태양광이 어려운 용도지역 1차 제외 | 브이월드 토지이용계획 |
| 이격거리 | 계통·용도 통과 토지만. 시군 조례의 주거지·도로 이격거리 충족 추정 + 2026.9.18 시행령 전후 비교("9.18로 새로 가능") | 브이월드 건물·도로 데이터 + 조례 규칙(`setback_rules.json`) |

알림은 **세 조건을 통과한 신규 물건**만 보낸다. 나머지는 대시보드에서 볼 수 있다.

## 2. 지금의 실행 구조 (2026-12 기준)

```
[내 PC 작업 스케줄러: SolarAuction, 08:17~22:17 2시간마다]
   pythonw C:\Solar_Notice\pc_run.py
     0) GitHub에 새 코드가 있으면 받고(auto_update.py) 새 코드로 다시 시작
     1) 서버에서 settings.json(웹 화면에서 바꾼 조회 지역 등) 받기 (FTP)
     2) onbid_alert.py 실행 → 온비드·법원경매 수집, 한전·브이월드 판정, 알림 전송, dash_data.json 생성
     3) 결과·기록·캐시를 서버(아이비호스팅)로 올리기 (FTP)
     3-1) search_collect.py → 물건 검색 페이지용 전국 경매·공매 데이터 (오래된 지역부터 10분까지), 바뀐 srch_*.json만 올리기
     4) mirror.py → 네이버 웍스 드라이브에 사본 (바뀐 파일만, 한 개씩, 해시 확인)

[내 PC 작업 스케줄러: SolarAuction_Update, 5분마다]
   pythonw C:\Solar_Notice\auto_update.py
     GitHub main이 바뀌었을 때만 git merge --ff-only → server/·docs/ 등이 바뀌었으면 deploy_server.py
     → 텔레그램 "새 코드 반영 완료". 수집 중(pc_run.lock)이면 건너뜀. PC에서 고친 파일과 겹치면 안 바꾸고 텔레그램으로 알림

[아이비호스팅 https://solarnitice.ivyro.net (PHP만 동작)]
   index.php      대시보드 (비밀번호: main)
   favorites.php  찜 목록
   search.php     경매·공매 물건 검색 (태양광과 무관, 전국 부동산 전체, 비밀번호: main)
   research.php   주소 하나 직접 조사 (비밀번호: research) → research_api.php → solar_lib.php
   map.php        시군 조례 지도·리별 가능 범위·번지별 판정 (비밀번호: research)
   settings.php   조회 설정 저장 (SETTINGS_PASSWORD)
   cheongyak.php  청약 정보 검색 (비밀번호: main) — PC가 올린 cy_data.json을 화면에서 필터
```

- **2026-10-22부터 호스팅이 PHP의 exec를 막아** 서버에서 파이썬을 못 돌린다 → 수집은 PC에서, 서버는 화면과 주소 조사(PHP로 옮긴 판정 엔진)만 한다.
- GitHub Actions의 옛 워크플로(onbid-alert.yml, server-trigger.yml)는 현재 쓰지 않는다 (비활성). GitHub Pages(`docs/`)도 옛 공개 화면이라 실사용은 아이비호스팅 쪽.
- PC가 꺼져 있으면 그 시간 수집은 건너뛴다.

### 폴더

| 위치 | 용도 |
|---|---|
| `C:\Solar_Notice` | **실행·수정 폴더 (여기서만 고칠 것)**. git 저장소 |
| `W:\내 드라이브\Solar_Notice` | 네이버 웍스 드라이브 사본 (보기·보관용, 수집 때마다 덮어씀) |
| `W:\내 드라이브\Backup\Solar_Notice_backup\Solar_Notice_YYYYMMDD` | 주간 전체 백업 (작업 SolarAuction_Backup, 월 12:40, 최근 4개 유지) |
| GitHub `coldankim/SolarAuction` (public) | 코드 보관. 비밀 파일은 .gitignore |
| 서버 `/public_html/` + `/public_html/_app_<APP_DIR_KEY>/` | 화면 PHP / 앱 폴더(데이터·캐시·비밀값). 앱 폴더 이름은 노출 금지 |
| `C:\Users\USER\Downloads\Solar_notice` | 2026-11-12 이전 옛 사본 (안 씀) |

## 3. 파일 구성

### PC 수집 (파이썬, 표준 라이브러리만)
| 파일 | 역할 |
|---|---|
| `pc_run.py` | 작업 스케줄러 진입점. 설정 받기 → 수집 → 서버 업로드 → 웍스 사본. 로그 `logs/pc_run.log`, 수집 출력 `logs/pc_stdout.log`. 중복 실행 잠금 `pc_run.lock` |
| `onbid_alert.py` | 본체. 온비드 조회, 법원경매 합치기, 태양광 판정(`evaluate_all`), 알림(`Notifier`: 카카오+텔레그램), 대시보드 데이터. `--dry-run`, `--init`, `--test-kakao`, `--telegram-chat-id` 등 |
| `courtauction.py` | 법원경매 화면용 JSON 조회 (요청 간 2초, `COURT_REFRESH_HOURS`마다 새로 조회) |
| `kepco.py` | 한전 계통 조회 + 캐시(`kepco_cache.json`, 20시간 / 한전 장애 시 90일 전 값까지 사용). `safe_replace`(파일 바꿔치기 재시도)도 여기 |
| `landuse.py` | 브이월드 용도지역 조회 + 1차 스크리닝, PNU 변환 |
| `setback.py` | 주거지·도로 이격 측정, 9.18 전후 비교 |
| `research.py` | 주소 하나 판정 (CLI). 서버판은 `server/solar_lib.php` |
| `cheongyak_collect.py` | 청약 정보 수집 (청약홈 분양정보·경쟁률, LH 분양임대공고) → `cy_data.json`. pc_run.py가 알림 수집 뒤 부름(3시간 간격). 캐시 `cy_cache.json`. `--check`로 API 신청 상태 확인, `--force`로 바로 수집 |
| `search_collect.py` | 물건 검색 페이지 데이터. 온비드는 시도, 법원경매는 시군구 단위로 `SEARCH_REFRESH_HOURS`(24)마다 새로 조회, 한 실행 `SEARCH_BUDGET_MIN`(10분)·온비드 하루 `SEARCH_ONBID_MAX_CALLS`(400)회까지. 상태 `search_state.json`, 결과 `search_out/srch_<시도코드>.json`·`srch_meta.json`. `--status`로 지역별 조회 시각 |
| `mirror.py` | 웍스 드라이브 사본. `python mirror.py --all` 이면 전체 해시 비교 |
| `backup.ps1` | 주간 전체 백업 (robocopy, 한 스레드) |
| `auto_update.py` | GitHub 새 코드 받기 + 필요하면 서버 배포 (5분마다, pc_run 시작 때도). 상태 `logs/update_state.json`(마지막 배포 커밋), 로그는 `logs/pc_run.log`의 "[업데이트]" 줄. 5분 작업이 없으면 pc_run이 `schtasks`로 등록 |
| `update_now.bat` | 더블클릭: 지금 바로 새 코드 받기·배포 (`auto_update.py --now`) |
| `pc_task_install.ps1` | 작업 스케줄러 세 개 등록 (수집, 5분 업데이트, 주간 백업) |
| `deploy_server.py` | 서버로 코드·화면 배포 (FTP). `--with-data`는 처음 한 번만 |
| `config.env` | 공개 가능한 운영 설정 (최대 알림 수, 링크, 법원경매 사용 여부 등) |
| `settings.json` | 조회 지역·물건 조건·kW 기준. **웹 설정 화면에서 바꾸고**, 수집 때마다 서버에서 받아 옴 |

### 기록·캐시 (PC↔서버 동기화)
`seen_items.json`(본 물건·알림 여부·판정), `state.json`(지난 조회 지역), `kepco_cache.json`, `landuse_cache.json`, `court_cache.json`, `setback_cache.json`, `dash_data.json`(대시보드), `onbid_alert.log`.
`logs/kepco_status.json` — 한전 중단 시작 시각 (복구 알림용, PC에만).

### 서버 (PHP, `server/` → 배포)
| 파일 | 역할 |
|---|---|
| `auth.php` | 페이지별 비밀번호 쿠키 인증 (`sa_require_page`, `sa_require_api`) |
| `index.php`, `favorites.php`, `data.php`, `fav_api.php` | 대시보드·찜 |
| `research.php`, `research_api.php` | 주소 조사 |
| `solar_lib.php` | 판정 엔진 PHP판 (한전·브이월드 직접 호출, 국내 IP). **파이썬 판정 규칙을 바꾸면 여기도 같이 고칠 것** |
| `search.php` | 물건 검색 화면 + `?meta=1`, `?f=<시도코드>` (앱 폴더 srch_*.json을 gzip으로). 거르기·정렬은 브라우저에서 |
| `map.php` | 지도 데이터 API (`?data=1`, `?cells=`, `?areas=`, `?zone=`, `?at=`) |
| `settings.php`, `trigger.php` | 설정 저장 / 옛 서버 실행 트리거(지금은 exec 막혀 503) |

### 화면 (`docs/`)
`index.html`(대시보드), `research.html`, `map.html`(Leaflet 1.9.4 + OSM/Esri 위성), `style.css`, `solar.js`(공통 표시: 평·㎡, 용도지역·이격·조례 줄, 물건 구분(토지·임야·지붕형), 종합 판정. **용도지역 목록은 `landuse.py`·`solar_lib.php`와 같이 고칠 것**). `style.css`·`solar.js`를 고치면 화면들의 `?v=` 숫자도 올린다. 배포 시 앱 폴더의 `view_*.html`로 올라가고 PHP가 로그인 뒤 내보낸다.

### 조례 (`ordin/`)
| 파일 | 역할 |
|---|---|
| `collect.py` | 법제처(law.go.kr) 웹에서 전국 조례 태양광 조항 수집 → `review/*.txt` (사이트 부담 적게) |
| `rules_reviewed.json` | 사람이(Claude가) 직접 읽고 정리한 시군별 이격 기준 |
| `build_rules.py` | → `setback_rules.json` |
| `history.py`, `hist_reviewed.json`, `hist_build.py` | 조례 개정 이력 → `history_timeline.json` |
| `build_map.py` | 시군 경계(`sgg_raw.json`, 브이월드) + 규칙 → `sgg_map.json` (지도용) |

조례가 바뀌면: `collect.py` → 바뀐 곳만 `rules_reviewed.json` 재검토 → `build_rules.py` → `build_map.py` → `deploy_server.py`.

## 4. 지도(map.php) 요약

- 확대 단계: ~11 시군 색 → 12↑ 시군 테두리 → 13↑ 리·동 경계 → 14↑ 리별 가능 범위 격자 → 16↑ 번지별 색, 누르면 주소·복사·자세히 판정.
- 격자 값: 0 범위 밖, 1 이격 미달, 2 9.18로 새로 가능, 3 원래 가능, **4 주거·상업지역(회색), 5 공업지역(갈색)** — 용도지역은 브이월드 `LT_C_UQ111`의 uname 기준.
- 건물이 너무 많은 리(8,000동↑)는 "건물이 너무 많아 계산 안 함"으로 흐리게 표시.
- 가능 범위는 이격만 본 것. 계통·용도는 "자세히 판정"에서 확인.
- 서버 캐시: 앱 폴더 `pcache/<종류>/md5.php`.
- 한전 중단 중 계통 값: 주소 검색·지도(PHP)는 PC가 올린 `kepco_cache.json`도 읽는다 (`sl_kepco_old`): 지번 → 리 → 같은 리 다른 번지 → 읍면동 → 같은 읍면동 다른 마을. 받은 날짜를 화면에 표시하고, 근처 값이거나 90일이 지난 값은 "조건부"까지만 판정한다. 값은 400일 보관(`KEEP_TTL`), 알림 판정에는 90일까지만 쓴다.

## 5. 운영 방법

| 하고 싶은 일 | 방법 |
|---|---|
| 조회 지역·kW 기준 바꾸기 | 대시보드 설정 화면 (SETTINGS_PASSWORD) → 다음 수집부터 반영 |
| 지금 바로 한 번 수집 | `python C:\Solar_Notice\pc_run.py` (또는 작업 스케줄러에서 SolarAuction 실행) |
| 코드·화면 고친 뒤 PC·서버 반영 | **GitHub에서 PR 병합만 하면 5분 안에 자동** (텔레그램으로 알림). 바로 하려면 `update_now.bat` 더블클릭. 직접: `python deploy_server.py` |
| 페이지 비밀번호 바꾸기 | `API_key.env`의 `PAGE_PW_MAIN` / `PAGE_PW_RESEARCH` 수정 → `python deploy_server.py` |
| 실행 기록 보기 | `logs/pc_run.log`(요약), `logs/pc_stdout.log`(상세), 대시보드 상단 "마지막 실행" |
| 텔레그램 chat_id 확인 | `python onbid_alert.py --telegram-chat-id` |
| 작업 스케줄러 다시 등록 | `pc_task_install.ps1` (관리자 PowerShell) |
| 웍스 사본 전체 점검 | `python mirror.py --all` |

## 6. 현재 상태와 알려진 문제

- **한전 계통 API 중단 (2026-11-23~, 진행 중).** 한전이 2026-11-20 개인정보 유출 사고 뒤 외부 서비스를 막아 `bigdata.kepco.co.kr`이 503 점검 화면만 돌려준다. 공공데이터포털의 한전 분산전원 API도 같은 서버라 대체 불가.
  - 프로그램은 503을 보면 즉시(0.3초) 그 실행에서 한전 조회를 멈추고, 90일 안의 예전 조회 값으로 판정한다. 예전 값이 없는 새 물건은 "계통 조회실패/대기".
  - **한전이 다시 응답하면 텔레그램으로 "한전 계통 조회가 다시 됩니다" 알림을 한 번 보낸다** (`onbid_alert.kepco_watch`, 상태 `logs/kepco_status.json`). 이후 자동으로 정상 판정으로 돌아간다.
  - 예전 값의 90일 한도는 2027-02 말쯤 다 차므로, 그때까지 한전이 안 열리면 대책 필요.
  - **재개 뒤 인증키 재발급이 필요한 경우**(401이 계속, 403, 200인데 오류 메시지, 로그인 화면): "서버는 응답하지만 조회 거부"로 보고 텔레그램으로 한 번 알린다. 이때 빈 결과로 캐시하지 않는다. 새 키를 넣은 뒤 `python kepco.py --check`로 확인 (정상/중단/거부 표시).
- **아이비호스팅 exec 차단 (2026-10-22~).** 서버 수집 불가 → PC 실행 중. PC가 꺼지면 수집 안 됨.
- 국토부 토지이용규제 API는 제공기관 오류(2026-09 기준)로 미사용, 브이월드로 대체.
- 판정 로직의 9.18 이전 기준(rule_before)은 지금 조례 기준이라, 9.18 이후 개정한 시군은 "새로 가능"을 덜 잡는다.

## 7. 함정·규칙 (꼭 지킬 것)

**보안**
- 비밀값은 `API_key.env`, `ftp.env`, 서버 `.env.php`(첫 줄 `<?php exit; ?>`)에만. 저장소·대화·문서에 값을 쓰지 않는다.
- **이 호스팅은 .htaccess를 무시한다** → 평문 비밀 파일(.env 등)을 올리면 웹에 그대로 노출된다 (2026-09-30 실제 사고). 비밀은 반드시 .php 안에.
- 서버 앱 폴더 이름(`_app_<APP_DIR_KEY>`)은 노출 금지. chmod로는 웹 차단이 안 된다.
- 로컬에서 카카오 전송 테스트 금지 (refresh_token이 한쪽만 바뀜). 텔레그램 단독 테스트는 괜찮다.

**네이버 웍스 드라이브(W:)**
- 가상 드라이브라 **여러 파일을 동시에 쓰거나 이름을 바꾸면 내용이 다른 파일 것으로 섞인다** (robocopy /MT로 4358개 중 329개 손상, settings.json에 로그 내용이 들어간 사례). → 거기서 직접 실행하지 않고, 사본은 한 개씩 복사 + 해시 확인(mirror.py), 백업은 한 스레드 robocopy.
- TeraBox 등 다른 동기화 프로그램이 이 폴더를 건드리지 않게 할 것 (11-27 제외함).

**외부 API**
- 온비드: 차세대 `apis.data.go.kr/B010003/OnbidRlstListSrvc2` (옛 API 불통). 공공데이터포털 키는 계정당 1개.
- 온비드 PNU 11번째 자리(산)는 0/1, 표준은 1/2 → 변환 필요.
- 한전: 옛 시 코드(화성 590)·옛 읍면명(향남면)을 쓰는 곳이 있음, 빠른 연속 호출 시 401, 단위 kW, `Accept: application/json`이면 406.
- 브이월드: 해외 IP 차단 (PC·호스팅은 국내라 직접 호출). 호스팅 WAF가 쿼리 속 `https://`와 Accept 헤더 없는 요청을 403 차단.
- 청약: 청약홈(api.odcloud.kr, data.go.kr 15098547·15098905)과 LH(B552555/lhLeaseNoticeInfo1, 15058530)는 같은 공공데이터포털 키를 쓰지만 서비스마다 활용신청이 필요. LH는 국내 IP 필요.
- 법원경매: 상세 딥링크 불가 → 사건검색 화면 + 사건번호 복사 버튼. 요청 간격 지킬 것.
- law.go.kr·법원 사이트는 부하를 적게 (연속 요청 자제).

**코드**
- 파일 저장은 `임시파일 → kepco.safe_replace` (Windows에서 다른 프로그램이 잡고 있으면 재시도).
- 판정 규칙을 고치면 파이썬(`kepco/landuse/setback/onbid_alert`)과 PHP(`server/solar_lib.php`) 둘 다 고친다.
- 커밋은 `C:\Solar_Notice`에서. 브라우저 로그인 폼에 비밀번호를 대신 입력하지 않는다 (테스트는 `.claude/mock_server.py` + 쿠키 파일).
- PC 폴더의 추적 파일을 직접 고치면 자동 업데이트가 그 파일과 겹칠 때 멈춘다 (텔레그램 알림). 고칠 것은 GitHub PR로.

## 8. 개발 연혁 (요약)

| 시기 | 내용 |
|---|---|
| 2026-09-28 | 온비드 신규 물건 카톡 알림 + 대시보드 (GitHub Actions) |
| 2026-09-29 | 한전 계통 필터, 텔레그램 추가 |
| 2026-09-30 | 아이비호스팅으로 실행 이전, 브이월드 용도지역, 법원경매 |
| 2026-10-02 | 전국 조례 이격 기준 수집·정리 |
| 2026-10-06 | 페이지 비밀번호 잠금, 앱 폴더 숨김 |
| 2026-10-27~28 | 9.18 전후 판정, 시군 지도, 조례 개정 이력, PHP 판정 엔진 |
| 2026-10-22 | 호스팅 exec 차단 → PC 작업 스케줄러 실행으로 전환 |
| 2026-11-02 | 지도에 용도지역(주거·상업/공업) 반영 |
| 2026-11-12~27 | 실행 폴더 이동(Downloads → 웍스 → C:), 웍스 사본·주간 백업 |
| 2026-11-23~ | 한전 API 중단 대응 (빠른 건너뛰기 + 예전 값 사용) |
| 2026-12-07 | 한전 503 즉시 감지(재시도로 수집이 15분 걸리던 문제 해결), 한전 복구 텔레그램 알림 |
