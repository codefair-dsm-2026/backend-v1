from datetime import datetime
from io import BytesIO
from pathlib import Path
from urllib.parse import quote
from typing import Annotated

from fastapi import APIRouter, File, HTTPException, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict
from pypdf import PdfReader
from sqlalchemy import DateTime, ForeignKey, Integer, String, inspect, text
from sqlalchemy.dialects.mysql import LONGTEXT
from sqlalchemy.orm import Mapped, mapped_column

from auth import Base, CurrentUser, DbSession, engine, utc_now
from config import OCR_LANGUAGE, PDF_FONT_PATH, TESSERACT_CMD, UPLOAD_MAX_BYTES

router = APIRouter(prefix="/documents", tags=["documents"])

PDF_EXTENSIONS = {".pdf"}
IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff"}
ALLOWED_EXTENSIONS = PDF_EXTENSIONS | IMAGE_EXTENSIONS
ALLOWED_IMAGE_CONTENT_TYPES = {
    "image/png",
    "image/jpeg",
    "image/webp",
    "image/bmp",
    "image/tiff",
}
UPLOAD_READ_CHUNK_SIZE = 1024 * 1024


class DocumentText(Base):
    __tablename__ = "document_texts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_email: Mapped[str] = mapped_column(
        String(255),
        ForeignKey("users.email", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, nullable=False)


class DocumentParagraph(Base):
    __tablename__ = "document_paragraphs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    document_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("document_texts.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    paragraph_index: Mapped[int] = mapped_column(Integer, nullable=False)
    content: Mapped[str] = mapped_column(LONGTEXT, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, nullable=False)


class DocumentResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    user_email: str
    title: str
    created_at: datetime


class DocumentParagraphResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    document_id: int
    paragraph_index: int
    content: str
    created_at: datetime


class DocumentListItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    title: str
    created_at: datetime


def init_documents_db() -> None:
    inspector = inspect(engine)
    table_names = set(inspector.get_table_names())

    with engine.begin() as connection:
        if "paragraph_expression_findings" in table_names:
            connection.execute(text("DROP TABLE paragraph_expression_findings"))

    if "document_texts" not in table_names:
        return

    column_names = {column["name"] for column in inspector.get_columns("document_texts")}
    with engine.begin() as connection:
        if "title" not in column_names:
            connection.execute(
                text(
                    "ALTER TABLE document_texts "
                    "ADD COLUMN title VARCHAR(255) NOT NULL DEFAULT 'untitled' "
                    "AFTER user_email"
                )
            )
        for column_name in ("original_filename", "content_type", "file_type", "extracted_text"):
            if column_name in column_names:
                connection.execute(text(f"ALTER TABLE document_texts DROP COLUMN {column_name}"))

    inspector = inspect(engine)
    if "document_paragraphs" in inspector.get_table_names():
        paragraph_column_names = {
            column["name"] for column in inspector.get_columns("document_paragraphs")
        }
        with engine.begin() as connection:
            if "text" in paragraph_column_names and "content" not in paragraph_column_names:
                connection.execute(
                    text("ALTER TABLE document_paragraphs CHANGE COLUMN text content LONGTEXT NOT NULL")
                )


def detect_file_type(filename: str, content_type: str) -> str:
    suffix = Path(filename).suffix.lower()

    if suffix in PDF_EXTENSIONS or content_type == "application/pdf":
        return "pdf"

    if suffix in IMAGE_EXTENSIONS or content_type.startswith("image/"):
        return "image"

    raise HTTPException(status_code=400, detail="PDF 또는 이미지 파일만 업로드할 수 있습니다.")


def validate_upload_file(filename: str, content_type: str, file_bytes: bytes) -> None:
    suffix = Path(filename).suffix.lower()

    if suffix not in ALLOWED_EXTENSIONS:
        raise HTTPException(status_code=400, detail="허용되지 않는 파일 확장자입니다.")

    if not file_bytes:
        raise HTTPException(status_code=400, detail="빈 파일은 업로드할 수 없습니다.")

    if len(file_bytes) > UPLOAD_MAX_BYTES:
        raise HTTPException(status_code=413, detail="업로드 가능한 파일 크기를 초과했습니다.")

    if suffix in PDF_EXTENSIONS:
        if content_type != "application/pdf":
            raise HTTPException(status_code=400, detail="PDF MIME 타입이 올바르지 않습니다.")
        if not file_bytes.startswith(b"%PDF"):
            raise HTTPException(status_code=400, detail="PDF 파일 시그니처가 올바르지 않습니다.")
        return

    if content_type not in ALLOWED_IMAGE_CONTENT_TYPES:
        raise HTTPException(status_code=400, detail="이미지 MIME 타입이 올바르지 않습니다.")

    signatures = {
        ".png": (b"\x89PNG\r\n\x1a\n",),
        ".jpg": (b"\xff\xd8\xff",),
        ".jpeg": (b"\xff\xd8\xff",),
        ".webp": (b"RIFF",),
        ".bmp": (b"BM",),
        ".tif": (b"II*\x00", b"MM\x00*"),
        ".tiff": (b"II*\x00", b"MM\x00*"),
    }
    if not any(file_bytes.startswith(signature) for signature in signatures[suffix]):
        raise HTTPException(status_code=400, detail="이미지 파일 시그니처가 올바르지 않습니다.")

    if suffix == ".webp" and file_bytes[8:12] != b"WEBP":
        raise HTTPException(status_code=400, detail="WEBP 파일 시그니처가 올바르지 않습니다.")


async def read_upload_file_with_limit(file: UploadFile) -> bytes:
    chunks: list[bytes] = []
    total_size = 0

    while True:
        chunk = await file.read(UPLOAD_READ_CHUNK_SIZE)
        if not chunk:
            break

        total_size += len(chunk)
        if total_size > UPLOAD_MAX_BYTES:
            raise HTTPException(status_code=413, detail="업로드 가능한 파일 크기를 초과했습니다.")
        chunks.append(chunk)

    return b"".join(chunks)


def extract_pdf_text(file_bytes: bytes) -> str:
    reader = PdfReader(BytesIO(file_bytes))
    page_texts = []

    for page in reader.pages:
        page_texts.append(page.extract_text() or "")

    return "\n".join(page_texts).strip()


def extract_image_text(file_bytes: bytes) -> str:
    try:
        from PIL import Image
        import pytesseract
    except ImportError as error:
        raise HTTPException(status_code=500, detail="이미지 OCR 패키지가 설치되지 않았습니다.") from error

    if TESSERACT_CMD:
        pytesseract.pytesseract.tesseract_cmd = TESSERACT_CMD

    try:
        image = Image.open(BytesIO(file_bytes))
        return pytesseract.image_to_string(image, lang=OCR_LANGUAGE).strip()
    except Exception as error:
        raise HTTPException(
            status_code=500,
            detail="이미지 OCR 처리에 실패했습니다. Tesseract 설치와 언어팩을 확인하세요.",
        ) from error


def extract_text(file_bytes: bytes, file_type: str) -> str:
    if file_type == "pdf":
        text = extract_pdf_text(file_bytes)
    else:
        text = extract_image_text(file_bytes)

    if not text:
        raise HTTPException(status_code=422, detail="추출된 텍스트가 없습니다.")

    return text


def split_text_to_paragraphs(text: str) -> list[str]:
    paragraphs: list[str] = []
    current_lines: list[str] = []

    for raw_line in text.splitlines():
        line = raw_line.strip()
        if line:
            current_lines.append(line)
            continue

        if current_lines:
            paragraphs.append("\n".join(current_lines))
            current_lines = []

    if current_lines:
        paragraphs.append("\n".join(current_lines))

    return paragraphs or [text.strip()]


def get_document_text_from_paragraphs(document_id: int, db) -> str:
    paragraphs = (
        db.query(DocumentParagraph)
        .filter(DocumentParagraph.document_id == document_id)
        .order_by(DocumentParagraph.paragraph_index.asc())
        .all()
    )
    return "\n\n".join(paragraph.content for paragraph in paragraphs)


def build_pdf(document: DocumentText, extracted_text: str) -> BytesIO:
    try:
        from reportlab.lib.pagesizes import A4
        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfbase.ttfonts import TTFont
        from reportlab.pdfgen import canvas
    except ImportError as error:
        raise HTTPException(status_code=500, detail="PDF 생성 패키지가 설치되지 않았습니다.") from error

    buffer = BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=A4)
    _, page_height = A4
    margin = 40
    usable_width = A4[0] - (margin * 2)
    y = page_height - margin
    font_name = "Helvetica"
    has_unicode_font = False

    font_candidates = [
        PDF_FONT_PATH,
        "C:\\Windows\\Fonts\\malgun.ttf",
        "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/truetype/nanum/NanumGothic.ttf",
    ]

    for font_path in font_candidates:
        if not font_path or not Path(font_path).exists():
            continue
        try:
            pdfmetrics.registerFont(TTFont("AppFont", font_path))
            font_name = "AppFont"
            has_unicode_font = True
            break
        except Exception:
            continue

    def wrap_line(line: str, font_size: int) -> list[str]:
        if not line:
            return [""]

        max_width = usable_width
        words = line.split()
        if not words:
            words = [line]

        wrapped: list[str] = []
        current = ""

        def fits(text: str) -> bool:
            return pdfmetrics.stringWidth(text, font_name, font_size) <= max_width

        for word in words:
            candidate = word if not current else f"{current} {word}"
            if fits(candidate):
                current = candidate
                continue

            if current:
                wrapped.append(current)
                current = ""

            if fits(word):
                current = word
                continue

            chunk = ""
            for char in word:
                candidate_chunk = chunk + char
                if fits(candidate_chunk):
                    chunk = candidate_chunk
                else:
                    if chunk:
                        wrapped.append(chunk)
                    chunk = char
            if chunk:
                current = chunk

        if current:
            wrapped.append(current)

        return wrapped or [""]

    def draw_line(line: str, font_size: int = 10) -> None:
        nonlocal y
        pdf.setFont(font_name, font_size)

        if not has_unicode_font:
            line = line.encode("latin-1", errors="replace").decode("latin-1")

        for wrapped_line in wrap_line(line, font_size):
            if y < margin:
                pdf.showPage()
                pdf.setFont(font_name, font_size)
                y = page_height - margin
            pdf.drawString(margin, y, wrapped_line)
            y -= font_size + 5

    draw_line(document.title, 14)
    draw_line(f"owner: {document.user_email}", 9)
    draw_line("", 9)

    for raw_line in extracted_text.splitlines():
        line = raw_line.strip()
        if not line:
            draw_line("", 10)
            continue

        while len(line) > 110:
            draw_line(line[:110], 10)
            line = line[110:]
        draw_line(line, 10)

    pdf.save()
    buffer.seek(0)
    return buffer


def build_content_disposition(filename: str) -> str:
    base_name = Path(filename).stem or "document"
    ascii_name = "".join(
        char
        if char.isascii() and (char.isalnum() or char in ("-", "_", "."))
        else "_"
        for char in base_name
    ).strip("_")
    if not ascii_name:
        ascii_name = "document"

    utf8_name = quote(f"{base_name}.pdf")
    return f'attachment; filename="{ascii_name}.pdf"; filename*=UTF-8\'\'{utf8_name}'


def get_user_document(document_id: int, user_email: str, db) -> DocumentText:
    document = db.get(DocumentText, document_id)
    if not document or document.user_email != user_email:
        raise HTTPException(status_code=404, detail="문서를 찾을 수 없습니다.")
    return document


@router.post("/upload", response_model=DocumentResponse)
async def upload_document(
    file: Annotated[UploadFile, File(...)],
    user: CurrentUser,
    db: DbSession,
):
    filename = file.filename or "uploaded-file"
    content_type = file.content_type or "application/octet-stream"
    file_type = detect_file_type(filename, content_type)
    file_bytes = await read_upload_file_with_limit(file)

    validate_upload_file(filename, content_type, file_bytes)
    ocr_text = extract_text(file_bytes, file_type)
    document = DocumentText(
        user_email=user.email,
        title=filename,
    )

    db.add(document)
    db.commit()
    db.refresh(document)

    paragraphs = [
        DocumentParagraph(
            document_id=document.id,
            paragraph_index=index,
            content=paragraph,
        )
        for index, paragraph in enumerate(split_text_to_paragraphs(ocr_text))
    ]
    db.add_all(paragraphs)
    db.commit()

    return document


@router.get("", response_model=list[DocumentResponse])
def list_documents(user: CurrentUser, db: DbSession):
    return (
        db.query(DocumentText)
        .filter(DocumentText.user_email == user.email)
        .order_by(DocumentText.id.desc())
        .all()
    )


@router.get("/list", response_model=list[DocumentListItem])
def list_document_titles(user: CurrentUser, db: DbSession):
    return (
        db.query(DocumentText)
        .filter(DocumentText.user_email == user.email)
        .order_by(DocumentText.id.desc())
        .all()
    )


@router.get("/{document_id}/paragraphs", response_model=list[DocumentParagraphResponse])
def list_document_paragraphs(document_id: int, user: CurrentUser, db: DbSession):
    document = get_user_document(document_id, user.email, db)
    return (
        db.query(DocumentParagraph)
        .filter(DocumentParagraph.document_id == document.id)
        .order_by(DocumentParagraph.paragraph_index.asc())
        .all()
    )


@router.delete("/{document_id}")
def delete_document(document_id: int, user: CurrentUser, db: DbSession):
    document = get_user_document(document_id, user.email, db)

    db.delete(document)
    db.commit()

    return {"message": "문서가 삭제되었습니다.", "id": document_id}


@router.get("/{document_id}/pdf")
def download_document_pdf(document_id: int, user: CurrentUser, db: DbSession):
    document = get_user_document(document_id, user.email, db)
    extracted_text = get_document_text_from_paragraphs(document.id, db)
    if not extracted_text:
        raise HTTPException(status_code=404, detail="저장된 문단이 없습니다.")

    pdf_buffer = build_pdf(document, extracted_text)

    return StreamingResponse(
        pdf_buffer,
        media_type="application/pdf",
        headers={"Content-Disposition": build_content_disposition(document.title)},
    )


@router.get("/{document_id}", response_model=DocumentResponse)
def get_document(document_id: int, user: CurrentUser, db: DbSession):
    document = get_user_document(document_id, user.email, db)

    return document
