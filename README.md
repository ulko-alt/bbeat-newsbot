# 슬랙 뉴스봇

배터리 구독 관련 뉴스를 찾아 Slack 채널에 보낸다. GitHub Actions 가 30분마다 KST 07시에서 23시 사이에 돌린다.

## 무엇을 하나

네이버 뉴스 검색 API(NAVER API HUB)를 주로 쓰고 구글 뉴스 RSS 를 보조로 쓴다. 제외어로 주가·증시 같은 잡음을 걸러내고, 같은 사건을 다룬 기사들은 한 소식으로 묶는다.

- 사업 직결·경쟁사 그룹은 새 소식이 생기면 바로 한 건씩 보낸다.
- 시장·중고, 규제·정책, 안전·사고 그룹은 대기열에 쌓아 두었다가 08시 30분과 17시 30분에 한 메시지로 보낸다.

상태는 `state/seen.json` 에 두고, 워크플로가 변경분을 저장소에 커밋한다.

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

## 키워드 고치는 법

1. `git pull` 로 최신 상태를 받는다.
2. `keywords.toml` 을 고친다.
3. `python3 -m newsbot.run --mode dry-run` 으로 결과를 본다. 발송하지 않고 상태도 쓰지 않는다.
4. 확인되면 커밋하고 푸시한다.

## 수동 실행

```
gh workflow run newsbot.yml -f mode=dry-run
```

모드는 `normal`, `dry-run`, `seed`, `test` 중 고른다. `seed` 는 지금 보이는 기사를 모두 본 것으로 표시하고 아무것도 보내지 않는다. `test` 는 시험 메시지 두 개를 보낸다.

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

네트워크를 쓰지 않는다. 가져오기와 발송은 모두 가짜 함수로 바꿔 돌린다.
