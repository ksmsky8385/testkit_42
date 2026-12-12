# NetPractice Tester 1.0

NetPractice 로컬 서버를 시작하고, 제출용 JSON을 브라우저에 입력해 목표를 검사하거나 평가 모드를 연습하는 도구다.

## 준비 및 실행

Linux에서 Python 3, Bash, 웹 브라우저가 필요하다. 과제 저장소 루트에서 아래 명령으로 스크립트를 내려받는다.

```sh
curl -fL 'https://raw.githubusercontent.com/ksmsky8385/testkit_42/main/42cursus/netpractice/tester_netpractice.py' -o tester_netpractice.py
```

과제 도구는 같은 루트의 `net_practice/` 또는 `net_practice.1.9/net_practice/`에 둔다. 두 경로에 사용할 수 있는 도구가 없으면, 루트에 있는 `net_practice.1.9.tgz`를 자동으로 푼다. 자동 압축 해제에는 Python 3.12 이상을 사용한다.

훈련 JSON을 재생하려면 `level1.json`부터 `level10.json`까지 과제 저장소 루트에 둔다. 스크립트의 `TRAINING_USERNAME`에는 JSON을 내보낼 때 사용했던 42 인트라 ID를 지정한다. 값을 비워 두면 운영체제 로그인 이름을 사용한다.

```sh
python3 tester_netpractice.py
```

**Open a dedicated browser window**를 선택하면 Chrome 또는 Chromium으로 별도 창을 연다. **Open manually**를 선택하면 터미널에 표시된 주소를 브라우저에서 직접 연다.

## 메인 메뉴

| 번호 | 동작 |
| --- | --- |
| 1 | 브라우저를 NetPractice 시작 화면으로 되돌린다. 이미 시작 화면에 있으면 새로고침한다. |
| 2 | **Replay Training JSON files**로 레벨별 JSON을 입력하고 **Check again**을 실행한다. 레벨을 확인한 뒤 터미널에서 Enter 또는 `y`를 눌러 다음으로 진행한다. |
| 3 | **Browse levels**에서 레벨 1~10을 직접 열고 JSON을 가져오거나 내보낸다. |
| 4 | **Start timed evaluation**으로 시간 제한이 있는 평가 연습을 시작한다. |
| 5 | 테스터를 종료한다. |

레벨 화면의 **Clear editable fields**는 수정 가능한 칸을 모두 비운 뒤 목표를 다시 검사한다. 잠긴 칸의 값은 유지된다.

## JSON 내보내기

**Browse levels → Export JSON file**을 선택하면 테스터가 먼저 `~/Downloads`에 JSON을 저장한다. 프로젝트 루트에 같은 레벨의 JSON이 없으면 새 파일을 루트로 옮긴다. 값이 모두 같으면 기존 파일을 유지한다. 값이 다르면 변경 전후를 보여주고 덮어쓸지 묻는다. 취소하면 임시로 저장한 JSON이 삭제된다.

## 평가 연습

레벨 6~10 중 무작위로 출제되는 3개 레벨을 15분 안에 푼다. 카운트다운은 브라우저에 표시된다. **Pause**와 **Resume**으로 시계를 멈추거나 이어갈 수 있고, 일시정지 시간은 결과에 포함되지 않는다. 터미널에서 Ctrl+C를 누르면 평가를 일찍 끝낼 수 있다.

시간이 지나면 **Time over**가 빨간색으로 표시된다. 팝업에서 시작 화면으로 돌아가거나 현재 레벨에 머물 수 있다. 세 번째 레벨까지 통과하고 **Next**를 누르면 터미널에 출제 순서, 레벨별 소요 시간, 전체 소요 시간(초)이 표시된다. 결과를 확인한 뒤 시작 화면으로 돌아갈지 선택한다.
