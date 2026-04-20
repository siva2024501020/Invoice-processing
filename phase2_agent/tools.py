"""
Tool functions for invoice processing Phase 2.
Uses Groq API (free, fast) + pdfplumber (local PDF text extraction).

No PDF upload to any cloud API needed — text is extracted locally by pdfplumber,
then sent to Groq's LLaMA model for classification and structured extraction.
"""

import os
import json
from typing import Any

import pdfplumber
from groq import Groq
from dotenv import load_dotenv

from models import InvoiceData

load_dotenv()

# Initialise Groq client
_groq = Groq(api_key=os.getenv("GROQ_API_KEY"))

# Model to use — llama-3.3-70b is Groq's most capable free model
GROQ_MODEL = "llama-3.3-70b-versatile"

# Paths
_BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_DB_PATH = os.path.join(_BASE_DIR, "db", "invoices.json")

# Cache: stores extracted PDF text so we don't read the file twice
_text_cache: dict[str, str] = {}


def _extract_text(file_path: str) -> str:
    """
    Extracts plain text from a PDF using pdfplumber (local, zero API cost).
    Caches the result so classify and extract share the same read.
    """
    if file_path in _text_cache:
        return _text_cache[file_path]

    text_parts = []
    with pdfplumber.open(file_path) as pdf:
        for page in pdf.pages:
            page_text = page.extract_text()
            if page_text:
                text_parts.append(page_text)

    text = "\n".join(text_parts).strip()
    _text_cache[file_path] = text
    return text


def cleanup_cached_text(file_path: str) -> None:
    """
    Removes a file's extracted text from the cache.
    Called by runner.py after a file is skipped or processed.
    """
    _text_cache.pop(file_path, None)


# ── Tool 1: Classify ──────────────────────────────────────────────────────────
def classify_document(file_path: str) -> str:
    """
    Classifies a PDF document by its text content.
    Extracts text locally using pdfplumber, then asks Groq to classify it.

    Args:
        file_path: The absolute path to the PDF file on disk.

    Returns:
        One of exactly three strings: 'Invoice', 'Tax Document', or 'Other'.
    """
    text = _extract_text(file_path)

    if not text:
        return "Other"  # Empty/scanned PDF with no extractable text

    prompt = (
        "Read the following document text and classify it into EXACTLY one of "
        "three categories: 'Invoice', 'Tax Document', or 'Other'.\n"
        "Reply with ONLY the category name — no explanation, no punctuation.\n\n"
        f"Document text:\n{text[:4000]}"  # First 4000 chars is enough to classify
    )

    response = _groq.chat.completions.create(
        model=GROQ_MODEL,
        messages=[{"role": "user", "content": prompt}],
        temperature=0.0,
        max_tokens=10,  # Only need one word back
    )
    return response.choices[0].message.content.strip()


# ── Tool 2: Extract ───────────────────────────────────────────────────────────
def extract_invoice_fields(file_path: str) -> dict:
    """
    Extracts structured invoice fields from a PDF invoice.
    Reuses cached text from classify_document — no second file read.

    Args:
        file_path: The absolute path to the PDF file on disk.

    Returns:
        A dict with keys: invoice_number, invoice_date, customer_address,
        vendor_address, net_amount, grand_total. Missing values are null.
    """
    text = _extract_text(file_path)

    prompt = (
        "Extract invoice fields from the document text below.\n"
        "Return a valid JSON object with EXACTLY these keys:\n"
        "  invoice_number, invoice_date, customer_address, vendor_address, "
        "net_amount, grand_total\n"
        "Use null for any field not found. net_amount and grand_total must be "
        "numbers (floats), not strings.\n\n"
        f"Document text:\n{text[:6000]}"
    )

    response = _groq.chat.completions.create(
        model=GROQ_MODEL,
        messages=[{"role": "user", "content": prompt}],
        response_format={"type": "json_object"},  # Forces valid JSON output
        temperature=0.0,
    )

    raw = response.choices[0].message.content
    extracted = json.loads(raw)

    # Validate and normalise with Pydantic
    data = InvoiceData(
        invoice_number=extracted.get("invoice_number"),
        invoice_date=extracted.get("invoice_date"),
        customer_address=extracted.get("customer_address"),
        vendor_address=extracted.get("vendor_address"),
        net_amount=extracted.get("net_amount"),
        grand_total=extracted.get("grand_total"),
    )

    # Clean up cache after extraction
    cleanup_cached_text(file_path)

    return data.model_dump(include={
        "invoice_number", "invoice_date", "customer_address",
        "vendor_address", "net_amount", "grand_total",
    })


# ── Tool 3: Save ──────────────────────────────────────────────────────────────
def save_invoice_record(invoice_json: str) -> str:
    """
    Saves a fully extracted invoice record to the database (db/invoices.json).
    Pure Python file write — zero API calls.

    Args:
        invoice_json: A JSON string of extracted invoice fields.

    Returns:
        'saved' on success, or an error message string on failure.
    """
    try:
        record = json.loads(invoice_json)

        existing: list = []
        if os.path.exists(_DB_PATH):
            with open(_DB_PATH, "r") as f:
                try:
                    existing = json.load(f)
                except json.JSONDecodeError:
                    existing = []

        existing.append(record)

        with open(_DB_PATH, "w") as f:
            json.dump(existing, f, indent=4)

        return "saved"
    except Exception as e:
        return f"error: {e}"
