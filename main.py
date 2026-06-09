from contextlib import asynccontextmanager

import uvicorn
from fastapi import FastAPI
from fastapi.responses import HTMLResponse

from auth import init_db, router as auth_router
from documents import init_documents_db, router as documents_router


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    init_documents_db()
    yield


app = FastAPI(lifespan=lifespan)
app.include_router(auth_router)
app.include_router(documents_router)


@app.get("/")
def home():
    return {"message": "FastAPI is running"}


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/test", response_class=HTMLResponse)
def test_page():
    return """
<!doctype html>
<html lang="ko">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>FastAPI Auth + Upload Test</title>
  <style>
    body {
      font-family: Arial, sans-serif;
      max-width: 760px;
      margin: 18px auto;
      padding: 0 12px;
      font-size: 13px;
    }
    h1 { font-size: 20px; margin: 0 0 12px; }
    h2 { font-size: 14px; margin: 0 0 8px; }
    .grid { display: grid; grid-template-columns: 1fr 1fr 1fr; gap: 10px; }
    section {
      border: 1px solid #ddd;
      padding: 10px;
      border-radius: 6px;
    }
    input, button {
      font-size: 12px;
      padding: 6px 7px;
      margin: 3px 0;
    }
    input {
      display: block;
      width: 100%;
      box-sizing: border-box;
    }
    button { cursor: pointer; }
    .buttons { display: flex; flex-wrap: wrap; gap: 4px; margin-top: 4px; }
    .buttons button { margin: 0; }
    .wide { grid-column: 1 / -1; }
    .doc-list { margin: 8px 0 0; padding-left: 18px; }
    .doc-list li { margin: 4px 0; }
    pre {
      min-height: 160px;
      max-height: 320px;
      overflow: auto;
      background: #f6f6f6;
      padding: 10px;
      margin: 0;
      white-space: pre-wrap;
      overflow-wrap: anywhere;
    }
    @media (max-width: 640px) {
      .grid { grid-template-columns: 1fr; }
      .wide { grid-column: auto; }
    }
  </style>
</head>
<body>
  <h1>API 테스트</h1>

  <div class="grid">
    <section>
      <h2>회원가입</h2>
      <input id="signupEmail" type="email" placeholder="email@example.com">
      <input id="signupPassword" type="password" placeholder="password">
      <div class="buttons">
        <button onclick="signup()">signup</button>
      </div>
    </section>

    <section>
      <h2>이메일 인증</h2>
      <input id="verifyToken" type="text" placeholder="verify token">
      <div class="buttons">
        <button onclick="verifyEmail()">verify</button>
      </div>
    </section>

    <section>
      <h2>로그인</h2>
      <input id="loginEmail" type="email" placeholder="email@example.com">
      <input id="loginPassword" type="password" placeholder="password">
      <div class="buttons">
        <button onclick="login()">login</button>
        <button onclick="me()">me</button>
        <button onclick="logout()">logout</button>
      </div>
    </section>

    <section>
      <h2>비밀번호 변경</h2>
      <input id="currentPassword" type="password" placeholder="current password">
      <input id="newPassword" type="password" placeholder="new password">
      <div class="buttons">
        <button onclick="changePassword()">change</button>
      </div>
    </section>

    <section>
      <h2>업로드</h2>
      <input id="documentFile" type="file" accept=".pdf,image/*">
      <div class="buttons">
        <button onclick="uploadDocument()">upload</button>
        <button onclick="listDocumentTitles()">list</button>
        <button onclick="listDocuments()">full</button>
      </div>
    </section>

    <section>
      <h2>문서 작업</h2>
      <input id="documentId" type="number" placeholder="document id">
      <div class="buttons">
        <button onclick="getDocument()">get</button>
        <button onclick="listParagraphs()">paragraphs</button>
        <button onclick="downloadPdf()">pdf</button>
        <button onclick="deleteDocument()">delete</button>
      </div>
    </section>

    <section class="wide">
      <h2>응답</h2>
      <pre id="output"></pre>
    </section>
  </div>

  <script>
    const output = document.getElementById("output");

    function show(data) {
      output.textContent = typeof data === "string" ? data : JSON.stringify(data, null, 2);
    }

    function showHtml(html) {
      output.innerHTML = html;
    }

    async function requestJson(url, options = {}) {
      const response = await fetch(url, {
        credentials: "same-origin",
        headers: { "Content-Type": "application/json", ...(options.headers || {}) },
        ...options,
      });
      const data = await response.json();
      show({ status: response.status, data });
    }

    function signup() {
      requestJson("/auth/signup", {
        method: "POST",
        body: JSON.stringify({
          email: document.getElementById("signupEmail").value,
          password: document.getElementById("signupPassword").value,
        }),
      });
    }

    function verifyEmail() {
      const token = document.getElementById("verifyToken").value;
      requestJson(`/auth/verify-email?token=${encodeURIComponent(token)}`);
    }

    function login() {
      requestJson("/auth/login", {
        method: "POST",
        body: JSON.stringify({
          email: document.getElementById("loginEmail").value,
          password: document.getElementById("loginPassword").value,
        }),
      });
    }

    function logout() {
      requestJson("/auth/logout", { method: "POST" });
    }

    function me() {
      requestJson("/auth/me");
    }

    function changePassword() {
      requestJson("/auth/change-password", {
        method: "POST",
        body: JSON.stringify({
          current_password: document.getElementById("currentPassword").value,
          new_password: document.getElementById("newPassword").value,
        }),
      });
    }

    async function uploadDocument() {
      const file = document.getElementById("documentFile").files[0];
      if (!file) {
        show("파일을 선택하세요.");
        return;
      }

      const formData = new FormData();
      formData.append("file", file);

      const response = await fetch("/documents/upload", {
        method: "POST",
        credentials: "same-origin",
        body: formData,
      });
      const data = await response.json();
      show({ status: response.status, data });
    }

    function listDocuments() {
      requestJson("/documents");
    }

    async function listDocumentTitles() {
      const response = await fetch("/documents/list", { credentials: "same-origin" });
      const data = await response.json();
      if (!response.ok) {
        show({ status: response.status, data });
        return;
      }

      if (!data.length) {
        show("업로드한 문서가 없습니다.");
        return;
      }

      const items = data.map((doc) => (
        `<li><b>${doc.id}</b> ${doc.title} <small>(${doc.created_at})</small></li>`
      )).join("");
      showHtml(`<ol class="doc-list">${items}</ol>`);
    }

    function getDocumentId() {
      return document.getElementById("documentId").value;
    }

    function getDocument() {
      requestJson(`/documents/${getDocumentId()}`);
    }

    function listParagraphs() {
      const id = getDocumentId();
      if (!id) {
        show("문서 ID를 입력하세요.");
        return;
      }
      requestJson(`/documents/${id}/paragraphs`);
    }

    function deleteDocument() {
      requestJson(`/documents/${getDocumentId()}`, { method: "DELETE" });
    }

    function downloadPdf() {
      const id = getDocumentId();
      if (!id) {
        show("문서 ID를 입력하세요.");
        return;
      }
      window.location.href = `/documents/${id}/pdf`;
    }
  </script>
</body>
</html>
"""


# 새 API는 아래에 계속 추가하면 됩니다.


if __name__ == "__main__":
    uvicorn.run("main:app", host="127.0.0.1", port=8000, reload=True)
