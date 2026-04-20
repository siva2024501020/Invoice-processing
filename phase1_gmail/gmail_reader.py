import os
import base64
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from dotenv import load_dotenv

# Load variables from .env file
load_dotenv()

# We are using readonly scope since we only need to read emails and download attachments
SCOPES = ['https://www.googleapis.com/auth/gmail.readonly']

# ---------------------------------------------------------------------------
# Keyword-based pre-filter — zero API calls, pure filename matching.
# A PDF is considered a likely invoice if its filename contains ANY of these
# keywords (case-insensitive). Adjust this list to match your email patterns.
# ---------------------------------------------------------------------------
INVOICE_KEYWORDS = [
    "invoice",
    "inv-",
    "inv_",
    "bill",
    "billing",
    "receipt",
    "payment",
    "purchase order",
    "po-",
    "po_",
    "tax invoice",
    "proforma",
]


def looks_like_invoice(filename: str) -> bool:
    """
    Returns True if the filename contains any invoice-related keyword.
    This is a zero-API-cost pre-filter to avoid downloading unrelated PDFs.
    """
    name_lower = filename.lower()
    return any(kw in name_lower for kw in INVOICE_KEYWORDS)


def authenticate_gmail():
    """Authenticates the user with Gmail API and returns the service object."""
    creds = None

    base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    token_path = os.path.join(base_dir, "credentials", "token.json")
    credentials_path = os.path.join(base_dir, "credentials", "credentials.json")

    if os.path.exists(token_path):
        creds = Credentials.from_authorized_user_file(token_path, SCOPES)

    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            flow = InstalledAppFlow.from_client_secrets_file(credentials_path, SCOPES)
            creds = flow.run_local_server(port=0)

        with open(token_path, 'w') as token:
            token.write(creds.to_json())

    print("[Success] Authenticated with Gmail API!")
    return build('gmail', 'v1', credentials=creds)


def get_attachments(service, user_id, msg_id, store_dir, remaining_slots):
    """
    Downloads invoice-like PDF attachments from a single email message.
    Uses filename keyword matching to skip unrelated PDFs — no API calls needed.

    Args:
        remaining_slots: How many more PDFs we are allowed to download.

    Returns:
        (downloaded, skipped_by_filter): counts of saved and filtered-out PDFs.
    """
    downloaded = 0
    skipped_by_filter = 0

    try:
        message = service.users().messages().get(userId=user_id, id=msg_id).execute()
        parts = message.get('payload', {}).get('parts', [])

        # Flatten nested parts recursively
        def find_parts(parts_list):
            all_parts = []
            for part in parts_list:
                if part.get('parts'):
                    all_parts.extend(find_parts(part.get('parts')))
                else:
                    all_parts.append(part)
            return all_parts

        all_parts = find_parts(parts)

        for part in all_parts:
            if downloaded >= remaining_slots:
                break

            filename = part.get('filename', '')
            if not filename.lower().endswith('.pdf'):
                continue

            # --- Zero-API pre-filter ---
            if not looks_like_invoice(filename):
                print(f"  [FILTER] Skipped (not invoice-like): {filename}")
                skipped_by_filter += 1
                continue

            # Download the PDF
            if 'data' in part['body']:
                data = part['body']['data']
            else:
                att_id = part['body']['attachmentId']
                att = service.users().messages().attachments().get(
                    userId=user_id, messageId=msg_id, id=att_id
                ).execute()
                data = att['data']

            file_data = base64.urlsafe_b64decode(data.encode('UTF-8'))
            path = os.path.join(store_dir, filename)

            with open(path, 'wb') as f:
                f.write(file_data)

            print(f"  [SAVED]  ({downloaded + 1}) {filename}")
            downloaded += 1

    except Exception as error:
        print(f'  [ERROR] Downloading attachments: {error}')

    return downloaded, skipped_by_filter


def process_invoices(service, max_emails=20, max_pdfs=5):
    """
    Scans recent emails, applies a filename keyword pre-filter,
    and downloads only invoice-like PDFs.

    Args:
        max_emails: How many emails to scan (search pool size).
        max_pdfs:   Hard cap on PDFs to download after the keyword filter.
    """
    print(f"[Phase 1] Scanning up to {max_emails} emails for invoice PDFs...")
    print(f"[Phase 1] Keyword filter active — only invoice-like filenames will be saved.")
    print(f"[Phase 1] Download cap: {max_pdfs} PDF(s) max.\n")

    query = "has:attachment filename:pdf"
    base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    invoices_dir = os.path.join(base_dir, "data", "invoices")
    os.makedirs(invoices_dir, exist_ok=True)

    total_downloaded = 0
    total_filtered = 0

    try:
        results = service.users().messages().list(
            userId='me', q=query, maxResults=max_emails
        ).execute()
        messages = results.get('messages', [])

        if not messages:
            print('[Phase 1] No emails found with PDF attachments.')
            return

        print(f"[Phase 1] Found {len(messages)} email(s) to scan.\n")

        for message in messages:
            if total_downloaded >= max_pdfs:
                print(f"[Phase 1] Download cap reached ({max_pdfs}). Stopping.")
                break

            remaining = max_pdfs - total_downloaded
            saved, filtered = get_attachments(
                service, 'me', message['id'], invoices_dir, remaining
            )
            total_downloaded += saved
            total_filtered += filtered

    except Exception as error:
        print(f'[Phase 1] Error: {error}')

    print(f"\n[Phase 1] Done.")
    print(f"  Saved to disk   : {total_downloaded} PDF(s)")
    print(f"  Filtered out    : {total_filtered} PDF(s) (non-invoice filenames)")
    print(f"  API calls used  : 0 for filtering (keyword match only)")
    print(f"  Phase 2 will make ~{total_downloaded * 2} Gemini API calls "
          f"({total_downloaded} classify + {total_downloaded} extract max).")


if __name__ == '__main__':
    service = authenticate_gmail()
    process_invoices(service, max_emails=20, max_pdfs=5)
