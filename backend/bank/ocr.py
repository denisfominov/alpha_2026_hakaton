import argparse
import base64
import io
import json
import re
import shutil
from datetime import date
from pathlib import Path

from backend.analysis import storage
from backend.bank import documents
from backend.llm import prompts
from backend.llm.client import LLM

VISION_ROLE = "vision"
MAX_TOKENS = 3000
DATE_LINES = 15
EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
PHONE = re.compile(r"\+7[\s(-]*\d{3}[\s)-]*\d{3}[\s-]*\d{2}[\s-]*\d{2}")
PAGE_NUMBER = re.compile(r"\d{1,3}")
DISCLAIMER = ("все права защищены", "исключительной собственностью", "несанкционированное копирование",
              "исключительно для информационных", "индивидуальной инвестиционной", "генеральная лицензия цб")
MONTHS = ("январ", "феврал", "март", "апрел", "ма", "июн", "июл", "август", "сентябр", "октябр", "ноябр", "декабр")
DATE = re.compile(r"\b(\d{1,2}) (январ|феврал|март|апрел|ма[яй]|июн|июл|август|сентябр|октябр|ноябр|декабр)\w* (20\d\d)",
                  re.IGNORECASE)
TITLE_MARK = "# "
BULLETS = re.compile(r"^(?:[□■▪●◦○▫]|[-*](?=\s))\s*")
HEADING = re.compile(r"^#{2,}\s*")


def page_images(pdf):
    from pypdf import PdfReader

    for page in PdfReader(str(pdf)).pages:
        images = [i.image for i in page.images]
        yield max(images, key=lambda image: image.width * image.height).convert("RGB") if images else None


def read_page(llm, image):
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", quality=90)
    url = "data:image/jpeg;base64," + base64.b64encode(buffer.getvalue()).decode()
    prompt = prompts.get("bank_ocr")
    return llm.chat([{"role": "user", "content": [{"type": "text", "text": prompt.text},
                                                 {"type": "image_url", "image_url": {"url": url}}]}],
                    role=VISION_ROLE, prompt=prompt, purpose="bank_ocr", max_tokens=MAX_TOKENS, temperature=0.0)


def clean_page(text):
    lines = []
    for line in (HEADING.sub("", line.strip()).replace("**", "") for line in text.splitlines()):
        if any(phrase in line.lower() for phrase in DISCLAIMER):
            break
        if line and not EMAIL.search(line) and not PHONE.search(line) and not PAGE_NUMBER.fullmatch(line):
            lines.append(BULLETS.sub("• ", line))
    return lines


def publish_date(lines):
    for line in lines:
        if found := DATE.search(line):
            day, month, year = found.groups()
            number = next(i for i, stem in enumerate(MONTHS, 1) if month.lower().startswith(stem))
            return date(int(year), number, int(day))
    return None


def recognize(pdf, llm):
    pages = []
    for number, image in enumerate(page_images(pdf), 1):
        pages.append(clean_page(read_page(llm, image)) if image else [])
        print(f"  page {number}: {len(pages[-1])} lines")
    first = pages[0] if pages else []
    title = next((line[len(TITLE_MARK):] for line in first if line.startswith(TITLE_MARK)), Path(pdf).stem)
    pages = [[line.removeprefix(TITLE_MARK) for line in page if line != TITLE_MARK + title] for page in pages]
    return title, publish_date(first[:DATE_LINES]), pages


def write_text(path, title, published, pages):
    head = [TITLE_MARK + title] + ([f"@date {published.isoformat()}"] if published else [])
    path.write_text("\n".join(head) + "\n" + documents.PAGE_BREAK.join("\n".join(page) for page in pages),
                    encoding="utf-8")


def add_to_catalog(pdf_name, title, published):
    catalog = documents.load_catalog()
    if any(entry["file"] == pdf_name for entry in catalog):
        return False
    catalog.append({"id": re.sub(r"\W+", "_", Path(pdf_name).stem.lower()).strip("_")[:40], "file": pdf_name,
                    "title": title, "date": published.isoformat() if published else "", "period": "", "note": ""})
    documents.CATALOG_FILE.write_text("[\n" + ",\n".join("  " + json.dumps(entry, ensure_ascii=False)
                                                         for entry in catalog) + "\n]\n", encoding="utf-8")
    return True


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Turn bank analytics PDFs into text for the bank search")
    parser.add_argument("pdfs", nargs="+", type=Path)
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()

    folder = documents.bank_dir()
    folder.mkdir(parents=True, exist_ok=True)
    conn = storage.connect()
    llm = LLM(on_call=lambda call: storage.record_llm_call(conn, call))
    try:
        for pdf in args.pdfs:
            target = folder / pdf.name
            if target.resolve() != pdf.resolve():
                shutil.copy2(pdf, target)
            path = documents.text_path(folder, pdf.name)
            if path.exists() and not args.force:
                print(f"{pdf.name}: text already exists, use --force to read it again")
                continue
            print(f"{pdf.name}: reading pages")
            title, published, pages = recognize(target, llm)
            write_text(path, title, published, pages)
            added = add_to_catalog(pdf.name, title, published)
            print(f"{pdf.name}: {len(pages)} pages saved to {path.name}" + (", added to the catalog" if added else ""))
    finally:
        llm.close()
        conn.close()
