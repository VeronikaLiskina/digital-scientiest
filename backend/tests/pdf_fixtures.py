"""Generate synthetic PDFs; no archive documents are test fixtures."""

import pymupdf


def make_pdf(text="Temporary test PDF", *, encrypted=False):
    with pymupdf.open() as document:
        document.new_page().insert_text((72, 72), text)
        options = dict(encryption=pymupdf.PDF_ENCRYPT_AES_256, owner_pw="owner", user_pw="secret") if encrypted else {}
        return document.tobytes(**options)
