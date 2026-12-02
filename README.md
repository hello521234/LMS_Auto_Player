# Canvas + LearningX 싸강 자동 시청 프로그램

Canvas 기반 대학 LMS(LearningX / 자이닉스 플레이어)의 주차별 강의 목록에서 **이미 완료된 영상과 PDF/문서 항목을 건너뛰고**, **미시청 동영상만 1배속 정배속으로 끝까지 순서대로 재생**하는 Python + Playwright 프로그램입니다.

## 주요 동작 방식

1. Chrome 창이 열리면 사용자가 **직접 학교 LMS에 로그인**하고 과목의 **주차별 강의 목록** 화면으로 이동합니다.
2. 터미널에서 `Enter`를 누르면 모든 주차 항목을 스캔합니다.
   - **제외 대상**: 빨간 PDF 아이콘/문서 파일, 비영상 항목, 이미 `완료 ✓` 또는 `출석`으로 표시된 동영상
   - **시청 대상**: 미완료(`-`) 상태인 동영상 강의만 대기열에 등록
3. 배속(`playbackRate`)이나 탐색 바(`currentTime`)를 건드리지 않고 **실제 1배속 정배속**으로 끝까지 시청합니다.
4. 본 강의 전 4초 저작권 안내 영상이 먼저 재생되는 경우 안내 영상 종료 후 본 강의로 전환될 때까지 자동으로 기다립니다.
5. `본 콘텐츠의 진도체크를 시작합니다`(`확인`) 및 `이전에 시청했던 ... 이어서 보시겠습니까?`(`예`) 확인 창이 뜨면 자동으로 클릭합니다.
6. 기본적으로 브라우저 음소거(`--mute-audio`)가 적용되어 소리가 나지 않습니다.
7. 영상이 끝나면 출결 서버 저장을 위해 기본 15초 대기한 뒤 목록으로 돌아가 완료 반영 여부를 다시 확인하고 다음 미시청 영상으로 이동합니다.

## 빠른 시작

1. **사전 준비**: Python 3.10 이상(설치 시 `Add Python to PATH` 체크)과 Chrome 또는 Edge가 설치되어 있어야 합니다.
2. **다운로드**:
   - GitHub 페이지 우측 상단 `Code` → `Download ZIP` 클릭 후 압축 해제 (또는 `git clone https://github.com/hello521234/LMS_Auto_Player.git`)
3. **패키지 설치** (최초 1회, 폴더에서 터미널을 열고 실행):
   ```bat
   pip install -r requirements.txt
   ```
   > PC에 Chrome이나 Edge가 설치되어 있지 않은 경우에만 `playwright install chromium`을 추가로 실행하세요.
4. **실행**: `run.bat` 더블클릭 또는 터미널에서:
   ```bat
   python main.py
   ```
5. 열린 Chrome 창에서 학교 LMS 로그인 후 **주차별 강의 목록**으로 이동한 뒤 터미널에서 `Enter` 입력

## 자주 쓰는 옵션

- `python main.py --dry-run` : 실제 재생 없이 어떤 영상이 시청 대상이고 어떤 PDF/완료 항목이 건너뛰어지는지 미리 확인
- `python main.py --keep-awake` : 자거나 외출할 때 Windows PC가 절전 모드로 들어가지 않도록 방지
- `python main.py --no-mute` : 소리 켜고 재생
- `python main.py --post-wait 20` : 영상 종료 후 출결 저장 대기 시간을 20초로 조정 (기본 15초)
- `python main.py --url "https://학교LMS주소"` : 시작 시 바로 해당 주소 열기
- `python main.py --yes` : 대기열 확인 프롬프트 없이 바로 시청 시작
- `python main.py --inspect` : 강의 목록이 제대로 잡히지 않을 때 DOM 구조를 `debug_dom.json`에 저장

## 장시간 외출/취침 시 주의사항

- **Windows 절전 방지**: `--keep-awake` 옵션을 켜고 실행하거나, Windows 전원 설정에서 절전 모드를 "안 함"으로 두면 중간에 PC가 잠드는 것을 막을 수 있습니다.
- **세션 로그아웃 방지**: 일부 학교 LMS는 장시간 활동이 없으면 세션이 만료될 수 있으며, 본 프로그램은 매 영상이 끝날 때마다 목록 페이지를 새로고침해 세션을 자연스럽게 갱신합니다.
- **강의 목록 인식이 안 될 때**: `python main.py --inspect` 실행 후 생성된 `debug_dom.json` 파일을 확인하면 학교별 커스텀 HTML 클래스에 맞춰 바로 보완할 수 있습니다.
