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
from sqlalchemy.dialects.mysql import LONGTEXT, JSON
from sqlalchemy.orm import Mapped, mapped_column

from auth import Base, CurrentUser, DbSession, engine, utc_now
from config import OCR_LANGUAGE, PDF_FONT_PATH, TESSERACT_CMD

router = APIRouter(prefix="/documents", tags=["documents"])

PDF_EXTENSIONS = {".pdf"}
IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff"}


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
    original_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    content_type: Mapped[str] = mapped_column(String(100), nullable=False)
    file_type: Mapped[str] = mapped_column(String(20), nullable=False)
    ocr_text: Mapped[str] = mapped_column("extracted_text", LONGTEXT, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, nullable=False)


class DocumentResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    user_email: str
    title: str
    original_filename: str
    content_type: str
    file_type: str
    ocr_text: str
    created_at: datetime


class DocumentListItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    title: str
    original_filename: str
    file_type: str
    created_at: datetime


class PreprocessParagraphInput(BaseModel):
    index: int
    text: str


class PreprocessDocumentRequest(BaseModel):
    value: list[PreprocessParagraphInput]


class ExpressionFindingInput(BaseModel):
    start_index: int
    end_index: int
    word: str
    reason: str
    replace_word: str


class ExpressionFindingRequest(BaseModel):
    value: list[ExpressionFindingInput]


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
    text: Mapped[str] = mapped_column(LONGTEXT, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, nullable=False)


class DocumentParagraphResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    document_id: int
    paragraph_index: int
    text: str
    created_at: datetime


class ParagraphExpressionFinding(Base):
    __tablename__ = "paragraph_expression_findings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    paragraph_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("document_paragraphs.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    start_index: Mapped[int] = mapped_column(Integer, nullable=False)
    end_index: Mapped[int] = mapped_column(Integer, nullable=False)
    word: Mapped[str] = mapped_column(String(255), nullable=False)
    reason: Mapped[str] = mapped_column(String(255), nullable=False)
    replace_word: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, nullable=False)


class ParagraphExpressionFindingResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    paragraph_id: int
    start_index: int
    end_index: int
    word: str
    reason: str
    replace_word: str
    created_at: datetime


def init_documents_db() -> None:
    inspector = inspect(engine)
    if "document_texts" not in inspector.get_table_names():
        return

    column_names = {column["name"] for column in inspector.get_columns("document_texts")}
    if "title" not in column_names:
        with engine.begin() as connection:
            connection.execute(
                text(
                    "ALTER TABLE document_texts "
                    "ADD COLUMN title VARCHAR(255) NOT NULL DEFAULT 'untitled' "
                    "AFTER user_email"
                )
            )


def detect_file_type(filename: str, content_type: str) -> str:
    suffix = Path(filename).suffix.lower()

    if suffix in PDF_EXTENSIONS or content_type == "application/pdf":
        return "pdf"

    if suffix in IMAGE_EXTENSIONS or content_type.startswith("image/"):
        return "image"

    raise HTTPException(status_code=400, detail="PDF 또는 이미지 파일만 업로드할 수 있습니다.")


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


def build_pdf(document: DocumentText) -> BytesIO:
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
    draw_line(f"file: {document.original_filename}", 9)
    draw_line("", 9)

    for raw_line in document.ocr_text.splitlines():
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


def get_user_paragraph(paragraph_id: int, document_id: int, user_email: str, db) -> DocumentParagraph:
    paragraph = db.get(DocumentParagraph, paragraph_id)
    if not paragraph or paragraph.document_id != document_id:
        raise HTTPException(status_code=404, detail="문단을 찾을 수 없습니다.")

    document = db.get(DocumentText, document_id)
    if not document or document.user_email != user_email:
        raise HTTPException(status_code=404, detail="문서를 찾을 수 없습니다.")

    return paragraph


@router.post("/upload", response_model=DocumentResponse)
async def upload_document(
    file: Annotated[UploadFile, File(...)],
    user: CurrentUser,
    db: DbSession,
):
    filename = file.filename or "uploaded-file"
    content_type = file.content_type or "application/octet-stream"
    file_type = detect_file_type(filename, content_type)
    file_bytes = await file.read()

    if not file_bytes:
        raise HTTPException(status_code=400, detail="빈 파일은 업로드할 수 없습니다.")

    ocr_text = extract_text(file_bytes, file_type)
    document = DocumentText(
        user_email=user.email,
        title=filename,
        original_filename=filename,
        content_type=content_type,
        file_type=file_type,
        ocr_text=ocr_text,
    )

    db.add(document)
    db.commit()
    db.refresh(document)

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


@router.post("/{document_id}/preprocess", response_model=list[DocumentParagraphResponse])
def save_preprocessed_paragraphs(
    document_id: int,
    payload: PreprocessDocumentRequest,
    user: CurrentUser,
    db: DbSession,
):
    document = get_user_document(document_id, user.email, db)

    db.query(DocumentParagraph).filter(DocumentParagraph.document_id == document.id).delete(
        synchronize_session=False
    )

    paragraphs = [
        DocumentParagraph(
            document_id=document.id,
            paragraph_index=item.index,
            text=item.text,
        )
        for item in payload.value
    ]

    db.add_all(paragraphs)
    db.commit()

    return (
        db.query(DocumentParagraph)
        .filter(DocumentParagraph.document_id == document.id)
        .order_by(DocumentParagraph.paragraph_index.asc())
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


@router.post(
    "/{document_id}/paragraphs/{paragraph_id}/expressions",
    response_model=list[ParagraphExpressionFindingResponse],
)
def save_expression_findings(
    document_id: int,
    paragraph_id: int,
    payload: ExpressionFindingRequest,
    user: CurrentUser,
    db: DbSession,
):
    paragraph = get_user_paragraph(paragraph_id, document_id, user.email, db)

    db.query(ParagraphExpressionFinding).filter(
        ParagraphExpressionFinding.paragraph_id == paragraph.id
    ).delete(synchronize_session=False)

    findings = [
        ParagraphExpressionFinding(
            paragraph_id=paragraph.id,
            start_index=item.start_index,
            end_index=item.end_index,
            word=item.word,
            reason=item.reason,
            replace_word=item.replace_word,
        )
        for item in payload.value
    ]

    db.add_all(findings)
    db.commit()

    return (
        db.query(ParagraphExpressionFinding)
        .filter(ParagraphExpressionFinding.paragraph_id == paragraph.id)
        .order_by(ParagraphExpressionFinding.start_index.asc())
        .all()
    )


@router.get(
    "/{document_id}/paragraphs/{paragraph_id}/expressions",
    response_model=list[ParagraphExpressionFindingResponse],
)
def list_expression_findings(
    document_id: int,
    paragraph_id: int,
    user: CurrentUser,
    db: DbSession,
):
    paragraph = get_user_paragraph(paragraph_id, document_id, user.email, db)
    return (
        db.query(ParagraphExpressionFinding)
        .filter(ParagraphExpressionFinding.paragraph_id == paragraph.id)
        .order_by(ParagraphExpressionFinding.start_index.asc())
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

    pdf_buffer = build_pdf(document)

    return StreamingResponse(
        pdf_buffer,
        media_type="application/pdf",
        headers={"Content-Disposition": build_content_disposition(document.title)},
    )


@router.get("/{document_id}", response_model=DocumentResponse)
def get_document(document_id: int, user: CurrentUser, db: DbSession):
    document = get_user_document(document_id, user.email, db)

    return document
