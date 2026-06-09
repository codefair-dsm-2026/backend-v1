# 계약서 검토 AI 서비스

간단하게 개발하기 위한 FastAPI 프로젝트입니다. 인증 코드는 `auth.py`, 설정값은 `config.py`에 분리되어 있습니다.

## 설치

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

## 설정

MySQL 서버가 켜져 있어야 합니다. DB는 앱 시작 시 자동 생성됩니다.

Redis는 세션과 이메일 인증 토큰 저장에 사용합니다. 둘 다 TTL이 지나면 자동 만료됩니다.

```powershell
$env:DATABASE_URL="mysql+pymysql://root:비밀번호@localhost:3306/codefair"
$env:REDIS_URL="redis://default:REgeRr1cicBrLZRAS66otXdfOIzwtKbA@voice-passenger-fantastic-18416.db.redis.io:16205"
$env:EMAIL_VERIFY_TTL_SECONDS="86400"
$env:SESSION_TTL_SECONDS="604800"
$env:UPLOAD_MAX_BYTES="10485760"
```

## 실행

```powershell
uvicorn main:app --reload
```

기본 주소는 `http://127.0.0.1:8000` 입니다.

## 개발

일반 API 코드는 `main.py`에 바로 추가하면 됩니다. 로그인/회원가입 관련 코드는 `auth.py`에 있습니다.

## 저장 방식

- MySQL `users` 테이블: 이메일, 비밀번호 해시, 이메일 인증 여부
- MySQL `document_texts` 테이블: 문서 ID, 로그인 사용자 이메일, 문서 제목, 생성 시각
- MySQL `document_paragraphs` 테이블: 문서 ID 외래 키, 문단 인덱스, 문단 내용
- Redis `email_verify:{token}`: 이메일 인증 토큰, 기본 TTL 24시간
- Redis `session:{session_id}`: 로그인 세션, 기본 TTL 7일
- 브라우저 쿠키 `session_id`: Redis 세션을 찾기 위한 ID만 저장

## 인증 API

- `POST /auth/signup` - 회원가입
- `GET /auth/verify-email?token=...` - 이메일 인증
- `POST /auth/login` - 로그인
- `POST /auth/logout` - 로그아웃
- `GET /auth/me` - 현재 로그인 사용자 확인
- `POST /auth/change-password` - 비밀번호 변경

회원가입 예시:

```json
{
  "email": "test@example.com",
  "password": "password123"
}
```

회원가입하면 서버 콘솔에 인증 링크가 출력됩니다. 그 링크를 브라우저에서 열면 이메일 인증이 완료됩니다.

## 문서 업로드 API

로그인 후 사용할 수 있습니다.

- `POST /documents/upload` - PDF/이미지 파일 보안 검사 후 문서와 문단 저장
- `GET /documents` - 내 업로드 문서 목록
- `GET /documents/list` - 내 업로드 문서 전체를 간단한 목록으로 조회
- `GET /documents/{document_id}` - 내 업로드 문서 상세 조회
- `GET /documents/{document_id}/paragraphs` - 문서 문단 목록 조회
- `GET /documents/{document_id}/pdf` - 저장된 문단 내용을 이어붙여 PDF로 다운로드
- `DELETE /documents/{document_id}` - 내 업로드 문서 삭제

DB에 저장되는 정보:

- 로그인 사용자 이메일
- 문서 제목: 업로드한 파일 이름 그대로 저장
- 저장 시각

추출된 텍스트는 빈 줄 기준으로 문단을 나눠 `document_paragraphs`에 저장합니다. 업로드 파일은 최대 `UPLOAD_MAX_BYTES` 바이트까지 허용하며, 확장자, MIME 타입, 파일 시그니처를 검사합니다.

이미지 OCR은 `pytesseract`를 사용합니다. 이미지에서 텍스트를 추출하려면 PC에 Tesseract OCR 프로그램과 필요한 언어팩이 설치되어 있어야 합니다.

```powershell
$env:TESSERACT_CMD="C:\Program Files\Tesseract-OCR\tesseract.exe"
$env:OCR_LANGUAGE="kor+eng"
```

저장된 텍스트를 다시 PDF로 받을 때 한글이 깨지면 한글 폰트 경로를 지정하세요.

```powershell
$env:PDF_FONT_PATH="C:\Windows\Fonts\malgun.ttf"
```

## 테스트 페이지

브라우저에서 아래 주소로 접속하면 회원가입, 이메일 인증, 로그인, 비밀번호 변경, 파일 업로드, 목록, 상세 조회, 삭제, PDF 다운로드를 테스트할 수 있습니다.

```text
http://127.0.0.1:8000/test
```

## Handoff

다음 에이전트가 이어서 작업할 때는 이 프로젝트의 의도를 먼저 이 섹션에서 보면 됩니다.

### 사용한 스택

- `FastAPI`: HTTP API와 테스트 페이지 제공
- `SQLAlchemy`: MySQL ORM과 테이블 생성
- `MySQL`: 사용자, 문서 기본 메타데이터, 문단 내용 저장
- `Redis`: 세션과 이메일 인증 토큰 저장, 둘 다 TTL 기반
- `passlib[bcrypt]`: 비밀번호 해시
- `pypdf`: 업로드된 PDF에서 텍스트 추출
- `pytesseract` + `Pillow`: 이미지 OCR
- `reportlab`: 저장된 텍스트를 PDF로 다시 생성

### 파일 역할

- `main.py`: 앱 진입점, lifespan 초기화, 라우터 연결, 테스트용 HTML
- `auth.py`: 회원가입, 로그인, 로그아웃, 이메일 인증, 비밀번호 변경, 세션 처리
- `documents.py`: PDF/이미지 업로드, 파일 보안 검사, 문단 저장, 목록 조회, 삭제, PDF 다운로드
- `config.py`: MySQL/Redis/OCR/PDF 관련 환경변수

### 클래스와 함수 선택 이유

- `Base`는 SQLAlchemy 공통 선언용 베이스입니다. `User`와 `DocumentText`가 같은 메타데이터를 공유하게 하려는 용도입니다.
- `User`는 이메일을 `primary key`로 씁니다. 이메일 중복 가입을 DB 레벨에서 막기 위해서입니다.
- `DocumentText`는 업로드된 문서의 ID, 소유자, 제목, 생성 시각을 저장합니다.
- `DocumentParagraph`는 문서 ID를 외래 키로 가지고 문단 인덱스와 문단 내용을 저장합니다.
- `SignupRequest`, `LoginRequest`, `ChangePasswordRequest`는 요청 검증용 Pydantic 모델입니다. API 입력을 명시적으로 제한하기 위해 사용합니다.
- `DocumentResponse`, `DocumentListItem`은 응답 형태를 나눠둔 모델입니다. 전체 상세와 목록 API의 payload 크기를 분리하려는 목적입니다.
- `SessionLocal`은 요청마다 SQLAlchemy 세션을 안전하게 열고 닫기 위한 팩토리입니다.
- `redis_client`는 세션 ID와 이메일 인증 토큰을 저장합니다. 로그인 상태와 인증 토큰을 서버 메모리 대신 Redis TTL에 맡기려는 선택입니다.
- `get_current_user()`는 쿠키의 `session_id`를 Redis에서 확인해서 현재 로그인 사용자를 찾습니다. 인증이 필요한 엔드포인트들은 이 의존성을 재사용합니다.
- `init_documents_db()`는 이전 표현 검토 테이블을 제거하고 기존 문서 테이블에서 텍스트/파일 타입 관련 컬럼을 정리합니다.
- `build_pdf()`는 문단 내용을 이어붙인 텍스트를 PDF로 재조합합니다. 글자가 페이지 폭을 넘지 않도록 자동 줄바꿈을 넣었습니다.
- `build_content_disposition()`는 PDF 다운로드 헤더를 만듭니다. ASCII fallback과 `filename*` UTF-8 값을 같이 넣어 한글 파일명도 안전하게 처리합니다.

### 데이터 흐름

1. 회원가입 시 `users`에 이메일과 비밀번호 해시를 저장합니다.
2. 이메일 인증 토큰은 Redis `email_verify:{token}`에 TTL로 저장합니다.
3. 로그인 성공 시 Redis `session:{session_id}`에 이메일을 저장하고 쿠키에는 `session_id`만 내려줍니다.
4. 업로드된 PDF 또는 이미지는 크기, 확장자, MIME 타입, 파일 시그니처를 검사합니다.
5. `document_texts`에는 문서 제목과 생성 시각 같은 기본 메타데이터를 저장합니다.
6. 추출된 텍스트는 문단으로 나눠 `document_paragraphs`에 저장합니다.
7. 문서 목록은 `GET /documents/list`, 상세는 `GET /documents/{document_id}`, 재다운로드는 `GET /documents/{document_id}/pdf`를 사용합니다.

### 다음 수정 시 주의점

- `main.py`의 `/test` HTML은 기능 확인용입니다. UI를 바꿔도 API 계약은 유지해야 합니다.
- `documents.py`에서 `title`은 현재 업로드한 파일명 그대로 들어갑니다.
- PDF 다운로드 헤더는 한글 파일명 문제를 피하려고 `Content-Disposition`을 직접 구성합니다.
- 이미지 OCR은 로컬에 Tesseract가 없으면 실패합니다. 이 경우 Python 패키지만 설치해도 동작하지 않습니다.

## AI 프롬포트
```
아래의 계약서 문단에서 불리하거나 문제가 될 수 있는 단어/표현을 여러 개 찾아줘. 
단어의 위치를 출력해주는데 띄어쓰기를 기준으로, 가장 첫 단어를 0번 인덱스부터 시작해.
또한 겹치는 부분이 있다면 하나로 통합해서 알려줘.

응답 형식
{
  "value": [
    { "start_index": number, "end_index": number, "word": string, "reason": string, "replace_word": string },
    { "start_index": number, "end_index": number, "word": string, "reason": string, "replace_word": string }
  ]
}

너는 인식된 텍스트를 전처리하는 AI야. 
내가 텍스트를 주면 텍스트 그대로지만 줄바꿈을 알아서 자연스럽게 해주며 하나의 문단으로 묶어줘 OCR에서 발생한 오타는 수정해줘.
문단을 묶는 조건은 위의 텍스트와 아래 텍스트가 연관이 있을 때야.
문단이 너무 길어지면 안돼. 문단은 최대 12줄로 제한해줘
응답 형식
{
  "value": [
    {
      "index": number,
      "text": string
    }
  ]
}
```
