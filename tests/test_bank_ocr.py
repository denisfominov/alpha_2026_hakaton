import shutil
from datetime import date

from backend.bank import documents, ocr

PAGES = [
    "Центр макроэкономического анализа\n- Шапка\n# Инфляция: основные выводы\n2 сентября 2026 года\n□ Цены выросли на 0,1%.\n"
    "analyst@alfabank.ru\n1",
    "## Прогноз\nПрогноз ставки — **15%** к концу года.\n2\nВсе права защищены. Материал не является рекомендацией.",
]


def test_pages_become_text_with_title_date_and_no_service_lines(tmp_path, monkeypatch):
    monkeypatch.setattr(ocr, "page_images", lambda pdf: iter([object(), object()]))
    replies = iter(PAGES)
    monkeypatch.setattr(ocr, "read_page", lambda llm, image: next(replies))
    title, published, pages = ocr.recognize("Inflation.pdf", llm=None)
    assert title == "Инфляция: основные выводы"
    assert published == date(2026, 9, 2)
    assert pages == [["Центр макроэкономического анализа", "• Шапка", "2 сентября 2026 года", "• Цены выросли на 0,1%."],
                     ["Прогноз", "Прогноз ставки — 15% к концу года."]]

    path = tmp_path / "Inflation.ocr.txt"
    ocr.write_text(path, title, published, pages)
    assert documents.read_pages(path)[1] == "Прогноз\nПрогноз ставки — 15% к концу года."


def test_new_document_is_added_to_the_catalog_once(tmp_path, monkeypatch):
    catalog = tmp_path / "catalog.json"
    shutil.copy(documents.CATALOG_FILE, catalog)
    monkeypatch.setattr(documents, "CATALOG_FILE", catalog)
    before = len(documents.load_catalog())
    assert ocr.add_to_catalog("Oil_review_2026.pdf", "Нефть: обзор", date(2026, 10, 1))
    assert not ocr.add_to_catalog("Oil_review_2026.pdf", "Нефть: обзор", date(2026, 10, 1))
    entries = documents.load_catalog()
    assert len(entries) == before + 1
    assert entries[-1] == {"id": "oil_review_2026", "file": "Oil_review_2026.pdf", "title": "Нефть: обзор",
                           "date": "2026-10-01", "period": "", "note": ""}
