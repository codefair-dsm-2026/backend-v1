from auth import Base, SessionLocal, User, create_database_if_missing, engine, hash_password
from documents import DocumentParagraph, DocumentText, init_documents_db


DUMP_USER_EMAIL = "user@asdf.com"
DUMP_TITLE = "dump-contract.pdf"
DUMP_PARAGRAPHS = [
    "제1조 본 계약은 갑과 을 사이의 서비스 제공 조건을 정하기 위한 문서입니다.",
    "제2조 을은 계약 기간 동안 선량한 관리자의 주의로 업무를 수행해야 합니다.",
    "제3조 계약 해지 시 미지급 대금은 해지일로부터 7일 이내에 정산합니다.",
]


def main() -> None:
    create_database_if_missing()
    Base.metadata.create_all(bind=engine)
    init_documents_db()

    db = SessionLocal()
    try:
        user = db.get(User, DUMP_USER_EMAIL)
        if not user:
            user = User(
                email=DUMP_USER_EMAIL,
                password_hash=hash_password("password123"),
                is_verified=True,
            )
            db.add(user)
        else:
            user.is_verified = True

        old_documents = (
            db.query(DocumentText)
            .filter(
                DocumentText.user_email == DUMP_USER_EMAIL,
                DocumentText.title == DUMP_TITLE,
            )
            .all()
        )
        for document in old_documents:
            db.delete(document)
        db.flush()

        document = DocumentText(user_email=DUMP_USER_EMAIL, title=DUMP_TITLE)
        db.add(document)
        db.flush()

        for index, content in enumerate(DUMP_PARAGRAPHS):
            db.add(
                DocumentParagraph(
                    document_id=document.id,
                    paragraph_index=index,
                    content=content,
                )
            )

        db.commit()
        print(f"dump user: {DUMP_USER_EMAIL}")
        print(f"document id: {document.id}")
        print(f"paragraphs: {len(DUMP_PARAGRAPHS)}")
    finally:
        db.close()


if __name__ == "__main__":
    main()
