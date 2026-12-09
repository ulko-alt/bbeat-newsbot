# 슬랙 뉴스봇

배터리 구독 관련 뉴스를 찾아 Slack 채널에 보낸다. GitHub Actions 가 30분마다 KST 07시에서 23시 사이에 돌린다.

## 무엇을 하나

네이버 뉴스 검색 API(NAVER API HUB)를 주로 쓰고 구글 뉴스 RSS 를 보조로 쓴다. 제외어로 주가·증시 같은 잡음을 걸러내고, 같은 사건을 다룬 기사들은 한 소식으로 묶는다.

- 사업 직결·경쟁사 그룹은 새 소식이 생기면 바로 한 건씩 보낸다.
- 시장·중고, 규제·정책, 안전·사고 그룹은 대기열에 쌓아 두었다가 08시 30분과 17시 30분에 한 메시지로 보낸다.

운영 워크플로는 실행할 때마다 최신 `main` 에서 `state/seen.json` 을 읽는다. 여기에는 본 기사와 발송 대기열, 이미 보낸 정기 발송 시각이 들어 있다. 실행이 실패해도 마지막 커밋 단계에서 변경분을 확인한다. 파일이 바뀌었으면 `state: 날짜 시각` 형식으로 `main` 에 직접 커밋하고 푸시한다. 다음 실행은 이 기록으로 중복 발송을 거른다.

## 구조

| 경로 | 역할 |
|---|---|
| `keywords.toml` | 설정과 검색어, 그룹 |
| `newsbot/config.py` | 설정 읽기 |
| `newsbot/sources.py` | 네이버·구글 가져오기와 파서 |
| `newsbot/filters.py` | 제목 정리, 제외어, 검색어 일치 |
| `newsbot/cluster.py` | 같은 소식 묶기 |
| `newsbot/press.py` | 도메인 -> 언론사 이름 |
| `newsbot/state.py` | 상태 파일, 정리, 정기 발송 시각 계산 |
| `newsbot/slack.py` | Slack 메시지 만들기, 웹훅 전송 |
| `newsbot/run.py` | 실행 진입점 |
| `state/seen.json` | 본 기사와 발송 상태 |
| `tests/` | 오프라인 단위 테스트 |
| `.github/workflows/newsbot.yml` | 예약 실행과 수동 실행 |
| `.github/workflows/test.yml` | PR 단위 테스트 |

## 키워드 고치는 법

1. `git pull` 로 최신 상태를 받는다.
2. `keywords.toml` 을 고친다.
3. 아래 로컬 확인 방법으로 발송 예정 기사를 본다.
4. 확인되면 커밋하고 푸시한다.

## 로컬에서 확인하는 법

외부 접속 없이 확인하려면 `python3 -m unittest discover -s tests` 를 쓴다.

실제 검색 결과를 보려면 저장소 루트에서 상태 파일을 임시 폴더에 복사하고 `--state` 로 그 복사본을 지정한다. `dry-run` 도 구글 뉴스 RSS 를 조회하고 네이버 키가 있으면 네이버 API 도 호출한다. 발송 예정 메시지만 출력하고 Slack 에 보내거나 상태 파일을 쓰지 않는다.

```sh
state_dir=$(mktemp -d) &&
  cp state/seen.json "$state_dir/seen.json" &&
  python3 -m newsbot.run --mode dry-run --state "$state_dir/seen.json"
```

## 수동 실행

```
gh workflow run newsbot.yml -f mode=dry-run
```

모드는 `normal`, `dry-run`, `seed`, `test` 중 고른다. `seed` 는 지금 보이는 기사를 모두 본 것으로 표시하고 아무것도 보내지 않는다. `test` 는 실제 Slack 채널에 시험 메시지를 보낸다. 기사가 없을 때도 연결 확인 메시지 한 개를 보낸다.

## 비밀값

아래 세 이름은 GitHub 저장소의 Secrets 에만 넣는다. 값은 파일이나 로그에 쓰지 않는다.

- `NAVER_CLIENT_ID`
- `NAVER_CLIENT_SECRET`
- `SLACK_WEBHOOK_URL`

네이버 키는 NAVER API HUB(네이버 클라우드 콘솔)에서 Application 을 만들고 「뉴스」 검색 API 를 고른 뒤 인증 정보의 Client ID·Client Secret 을 쓴다. 옛 네이버 개발자센터 키는 검색 API 를 새로 받을 수 없다. 키가 없으면 구글 뉴스만 쓴다.

## 끄는 법

예약 실행은 저장소 변수 `NEWSBOT_ENABLED` 가 `true` 일 때만 돈다. 잠시 끄려면 값을 바꾼다. 수동 실행은 이 값과 상관없이 된다.

```
gh variable set NEWSBOT_ENABLED --body false
```

워크플로를 통째로 끄려면 `gh workflow disable newsbot.yml` 을 쓴다.

다시 켜려면 `gh workflow enable newsbot.yml` 을 실행한다.

## 공개 저장소 주의

공개 저장소에서는 비밀값을 파일에 쓰지 않는다. 이 프로젝트는 환경 변수로만 값을 읽는다. 로컬에서 테스트할 때도 값을 파일에 적어 두지 말고 셸 환경 변수로 넣는다.

## 테스트

```
python3 -m unittest discover -s tests
```

PR 의 단위 테스트도 같은 명령을 쓴다. 테스트는 네트워크를 쓰지 않는다. 가져오기와 발송은 모두 가짜 함수로 바꿔 돌린다.
