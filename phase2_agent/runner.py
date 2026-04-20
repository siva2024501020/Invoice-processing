"""
Phase 2 runner - entry point for invoice AI extraction.

Run this AFTER phase1_gmail/gmail_reader.py has downloaded PDFs to data/invoices/.

Usage:
    cd "Invoice processing"
    python phase2_agent/runner.py
"""

import os
import sys
import json
import asyncio
import time

from dotenv import load_dotenv

# Resolve project root so imports work regardless of CWD
_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
sys.path.insert(0, _HERE)   # so "from agent import ..." works

load_dotenv(os.path.join(_ROOT, ".env"))

# ADK imports
from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService
from google.genai import types as adk_types

from agent import orchestrator_agent
from tools import cleanup_cached_text

# Paths
INVOICES_DIR = os.path.join(_ROOT, "data", "invoices")
DB_PATH = os.path.join(_ROOT, "db", "invoices.json")

APP_NAME = "invoice_processor"
USER_ID = "system"

# Rate limiting config
# Groq free tier is very generous (~30 req/min, 14400 req/day)
# Small delay still added to be safe
DELAY_BETWEEN_PDFS = 3         # seconds between PDFs (Groq is generous)
MAX_RETRIES = 3                 # retry attempts on errors
RETRY_BASE_DELAY = 10           # seconds to wait on first retry

# ── TEST MODE ─────────────────────────────────────────────────────────────────
# Set to 1 to process only the first PDF (for testing).
# Set to None to process ALL PDFs in data/invoices/.
MAX_PDFS_TO_PROCESS = 1


async def run_with_retry(runner, user_id, session_id, message, filename):
    """
    Runs the ADK pipeline for a single PDF with retry + exponential backoff.

    Returns:
        (success: bool, final_reply: str)
    """
    from tools import save_invoice_record  # import here to avoid circular import

    for attempt in range(1, MAX_RETRIES + 1):
        try:
            final_reply = ""
            save_was_called = False  # track if orchestrator called save_invoice_record

            async for event in runner.run_async(
                user_id=user_id,
                session_id=session_id,
                new_message=message,
            ):
                # Show each tool call and track save
                if hasattr(event, "content") and event.content:
                    for part in event.content.parts:
                        if hasattr(part, "function_call") and part.function_call:
                            tool_name = part.function_call.name
                            print(f"   [TOOL]   {tool_name}()")
                            if tool_name == "save_invoice_record":
                                save_was_called = True
                        elif hasattr(part, "function_response") and part.function_response:
                            resp = part.function_response.response
                            print(f"   [RESULT] {resp}")

                # Capture final agent reply
                if event.is_final_response():
                    if event.content and event.content.parts:
                        final_reply = event.content.parts[0].text or ""
                    print(f"   [DONE]   {final_reply.strip()}")

            # --- Fallback: if agent returned JSON but forgot to save ---
            if not save_was_called and final_reply.strip().startswith("{"):
                print(f"   [FALLBACK] Orchestrator skipped save — saving directly...")
                result = save_invoice_record(final_reply.strip())
                if result == "saved":
                    print(f"   [SAVED]  Fallback save successful.")
                    save_was_called = True
                else:
                    print(f"   [WARN]   Fallback save failed: {result}")

            return True, final_reply

        except Exception as e:
            err_str = str(e)
            is_rate_limit = "429" in err_str or "RESOURCE_EXHAUSTED" in err_str

            if is_rate_limit and attempt < MAX_RETRIES:
                wait = RETRY_BASE_DELAY * (2 ** (attempt - 1))
                print(f"   [RATE LIMIT] Quota exceeded. Waiting {wait}s before retry "
                      f"(attempt {attempt}/{MAX_RETRIES})...")
                time.sleep(wait)
            else:
                if is_rate_limit:
                    print(f"   [SKIPPED] {filename}: Rate limit hit after {MAX_RETRIES} retries.")
                else:
                    print(f"   [ERROR]   {filename}: {e}")
                return False, ""


async def process_all_pdfs() -> None:
    """
    Iterates over all PDFs in data/invoices/ and runs the ADK pipeline
    for each file. Results are saved to db/invoices.json by save_invoice_record.
    A delay of {DELAY_BETWEEN_PDFS}s is added between each PDF to respect
    the free-tier rate limit (~15 requests/minute).
    """
    # Guard: check for invoices
    if not os.path.exists(INVOICES_DIR) or not os.listdir(INVOICES_DIR):
        print("WARNING: No PDFs found in data/invoices/. Run gmail_reader.py first.")
        return

    pdf_files = [f for f in os.listdir(INVOICES_DIR) if f.lower().endswith(".pdf")]
    if not pdf_files:
        print("WARNING: No PDF files found in data/invoices/.")
        return

    # Apply test/full mode cap
    if MAX_PDFS_TO_PROCESS is not None:
        pdf_files = pdf_files[:MAX_PDFS_TO_PROCESS]
        print(f"[TEST MODE] Processing {len(pdf_files)} PDF(s) only.")
        print(f"            Change MAX_PDFS_TO_PROCESS in runner.py to None for all PDFs.")
    else:
        print(f"[FULL MODE] Processing all {len(pdf_files)} PDF(s).")

    # Ensure DB file exists
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    if not os.path.exists(DB_PATH):
        with open(DB_PATH, "w") as f:
            json.dump([], f)

    # Set up ADK Runner and Session
    session_service = InMemorySessionService()
    runner = Runner(
        agent=orchestrator_agent,
        app_name=APP_NAME,
        session_service=session_service,
    )

    session = await session_service.create_session(
        app_name=APP_NAME,
        user_id=USER_ID,
    )
    session_id = session.id

    print(f"\n[Phase 2] Starting - {len(pdf_files)} PDF(s) to process")
    print(f"[Phase 2] Delay between PDFs: {DELAY_BETWEEN_PDFS}s (free tier rate limit)")
    est_minutes = round((len(pdf_files) * DELAY_BETWEEN_PDFS) / 60, 1)
    print(f"[Phase 2] Estimated time: ~{est_minutes} minutes")
    print("=" * 60)

    success_count = 0
    skipped_count = 0
    deleted_count = 0
    error_count = 0

    for idx, filename in enumerate(pdf_files, start=1):
        file_path = os.path.join(INVOICES_DIR, filename)
        print(f"\n[{idx}/{len(pdf_files)}] Processing: {filename}")

        message = adk_types.Content(
            role="user",
            parts=[adk_types.Part(text=f"Process this invoice PDF: {file_path}")],
        )

        ok, reply = await run_with_retry(runner, USER_ID, session_id, message, filename)

        if ok:
            # If the agent said "Skipped" → not an invoice
            if "skip" in reply.lower():
                skipped_count += 1
                # Clean up the cached text (extract never ran, so cache has stale entry)
                cleanup_cached_text(file_path)
                try:
                    os.remove(file_path)
                    print(f"   [DELETED] {filename} removed from disk (not an invoice)")
                    deleted_count += 1
                except OSError as del_err:
                    print(f"   [WARN] Could not delete {filename}: {del_err}")
            else:
                success_count += 1
        else:
            error_count += 1

        # Wait between PDFs (skip delay after the last one)
        if idx < len(pdf_files):
            print(f"   [WAIT] Pausing {DELAY_BETWEEN_PDFS}s before next PDF...")
            time.sleep(DELAY_BETWEEN_PDFS)

    print("\n" + "=" * 60)
    print(f"[Phase 2] Complete!")
    print(f"  Invoices extracted : {success_count}")
    print(f"  Non-invoices deleted: {deleted_count} ({skipped_count} skipped)")
    print(f"  Errors             : {error_count}")
    print("[Phase 2] Results saved to db/invoices.json")
    print("Run the Phase 3 Streamlit dashboard to review invoices.")


def main():
    asyncio.run(process_all_pdfs())


if __name__ == "__main__":
    main()
