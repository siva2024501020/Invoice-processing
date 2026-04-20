"""
Phase 3 — Invoice Processing Dashboard
Streamlit UI to view, edit, and manage extracted invoices.
"""

import os
import json
import base64
import streamlit as st
import pandas as pd

# ── Paths ─────────────────────────────────────────────────────────────────────
_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB_PATH = os.path.join(_ROOT, "db", "invoices.json")
INVOICES_DIR = os.path.join(_ROOT, "data", "invoices")

# ── Page config ───────────────────────────────────────────────────────────────
st.set_page_config(
    page_title="Invoice Dashboard",
    page_icon="🧾",
    layout="wide",
    initial_sidebar_state="collapsed",
)

# ── Custom CSS ────────────────────────────────────────────────────────────────
st.markdown("""
<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@300;400;500;600;700&display=swap');

* { font-family: 'Inter', sans-serif; }

.stApp {
    background: linear-gradient(135deg, #1a1a2e 0%, #16213e 40%, #0f3460 100%);
    min-height: 100vh;
}

/* Header */
.dashboard-header {
    background: linear-gradient(90deg, #0f3460, #533483);
    border-radius: 16px;
    padding: 24px 32px;
    margin-bottom: 24px;
    display: flex;
    align-items: center;
    gap: 16px;
}
.dashboard-header h1 {
    color: white;
    font-size: 28px;
    font-weight: 700;
    margin: 0;
}
.header-icon {
    font-size: 36px;
}

/* Stat cards */
.stat-card {
    background: rgba(255,255,255,0.07);
    backdrop-filter: blur(10px);
    border: 1px solid rgba(255,255,255,0.12);
    border-radius: 16px;
    padding: 20px 24px;
    text-align: center;
    transition: transform 0.2s, box-shadow 0.2s;
}
.stat-card:hover {
    transform: translateY(-3px);
    box-shadow: 0 8px 32px rgba(0,0,0,0.3);
}
.stat-number {
    font-size: 42px;
    font-weight: 700;
    color: white;
    line-height: 1;
}
.stat-label {
    font-size: 12px;
    font-weight: 600;
    letter-spacing: 1.5px;
    text-transform: uppercase;
    color: rgba(255,255,255,0.5);
    margin-top: 6px;
}
.stat-erp    { border-top: 3px solid #00d4aa; }
.stat-except { border-top: 3px solid #ff6b6b; }
.stat-prog   { border-top: 3px solid #ffd93d; }
.stat-total  { border-top: 3px solid #6bcbff; }

/* Section heading */
.section-title {
    color: white;
    font-size: 18px;
    font-weight: 600;
    margin: 28px 0 12px;
    padding-bottom: 8px;
    border-bottom: 1px solid rgba(255,255,255,0.1);
}

/* Status badges */
.badge {
    display: inline-block;
    padding: 4px 12px;
    border-radius: 20px;
    font-size: 12px;
    font-weight: 600;
    letter-spacing: 0.5px;
}
.badge-erp      { background: rgba(0,212,170,0.2); color: #00d4aa; border: 1px solid #00d4aa; }
.badge-exception{ background: rgba(255,107,107,0.2); color: #ff6b6b; border: 1px solid #ff6b6b; }
.badge-progress { background: rgba(255,217,61,0.2);  color: #ffd93d; border: 1px solid #ffd93d; }

/* Buttons — fix hover text visibility */
.stButton > button {
    border-radius: 8px !important;
    font-weight: 500 !important;
    color: white !important;
    background: rgba(255,255,255,0.1) !important;
    border: 1px solid rgba(255,255,255,0.2) !important;
    transition: all 0.2s ease !important;
}
.stButton > button:hover {
    color: white !important;
    background: rgba(255,255,255,0.2) !important;
    border-color: rgba(255,255,255,0.4) !important;
    transform: translateY(-1px) !important;
}
.stButton > button:active {
    color: white !important;
    background: rgba(255,255,255,0.15) !important;
    transform: translateY(0) !important;
}
/* View button in table — blue accent */
.stButton > button[kind="secondary"] {
    color: #6bcbff !important;
    border-color: #6bcbff !important;
    background: rgba(107,203,255,0.1) !important;
}
.stButton > button[kind="secondary"]:hover {
    color: white !important;
    background: rgba(107,203,255,0.25) !important;
}
</style>
""", unsafe_allow_html=True)


# ── Data helpers ──────────────────────────────────────────────────────────────
def load_invoices() -> list[dict]:
    if not os.path.exists(DB_PATH):
        return []
    with open(DB_PATH, "r") as f:
        try:
            return json.load(f)
        except json.JSONDecodeError:
            return []


def save_invoices(data: list[dict]) -> None:
    with open(DB_PATH, "w") as f:
        json.dump(data, f, indent=4)


REQUIRED_FIELDS = [
    "invoice_number", "invoice_date", "customer_address",
    "vendor_address", "net_amount", "grand_total",
]


def compute_status(record: dict) -> str:
    """Compute display status from field completeness and edit history."""
    missing = [f for f in REQUIRED_FIELDS if not record.get(f)]
    if not missing:
        return "sent_to_erp"
    if record.get("_manually_edited"):
        return "in_progress"
    return "exceptions"


def badge_html(status: str) -> str:
    mapping = {
        "sent_to_erp": ("Sent to ERP", "badge-erp"),
        "exceptions":  ("Exception",   "badge-exception"),
        "in_progress": ("In Progress", "badge-progress"),
    }
    label, cls = mapping.get(status, ("Unknown", "badge-exception"))
    return f'<span class="badge {cls}">{label}</span>'


def get_pdf_path(record: dict) -> str | None:
    """Find the PDF file for this invoice record."""
    filename = record.get("processed_file") or record.get("invoice_number", "")
    # Try direct filename match
    candidates = [
        os.path.join(INVOICES_DIR, filename),
        os.path.join(INVOICES_DIR, filename + ".pdf"),
    ]
    for p in candidates:
        if os.path.exists(p):
            return p
    # Try any PDF in the folder
    if os.path.exists(INVOICES_DIR):
        for f in os.listdir(INVOICES_DIR):
            if f.lower().endswith(".pdf"):
                return os.path.join(INVOICES_DIR, f)
    return None


def pdf_to_base64(path: str) -> str:
    with open(path, "rb") as f:
        return base64.b64encode(f.read()).decode()


# ── State init ────────────────────────────────────────────────────────────────
if "view_idx" not in st.session_state:
    st.session_state.view_idx = None
if "filter_status" not in st.session_state:
    st.session_state.filter_status = "all"


# ── Load data ─────────────────────────────────────────────────────────────────
invoices = load_invoices()

# Enrich with computed status
for inv in invoices:
    inv["_status"] = compute_status(inv)

# Counts
total      = len(invoices)
erp_count  = sum(1 for i in invoices if i["_status"] == "sent_to_erp")
exc_count  = sum(1 for i in invoices if i["_status"] == "exceptions")
prog_count = sum(1 for i in invoices if i["_status"] == "in_progress")


# ════════════════════════════════════════════════════════════════════════════
# HEADER
# ════════════════════════════════════════════════════════════════════════════
st.markdown("""
<div class="dashboard-header">
    <span class="header-icon">🧾</span>
    <h1>Invoice Dashboard</h1>
</div>
""", unsafe_allow_html=True)

# ════════════════════════════════════════════════════════════════════════════
# STAT CARDS
# ════════════════════════════════════════════════════════════════════════════
c1, c2, c3, c4 = st.columns(4)

with c1:
    st.markdown(f"""
    <div class="stat-card stat-total">
        <div class="stat-number">{total}</div>
        <div class="stat-label">Total</div>
    </div>""", unsafe_allow_html=True)

with c2:
    st.markdown(f"""
    <div class="stat-card stat-erp">
        <div class="stat-number">{erp_count}</div>
        <div class="stat-label">Sent to ERP</div>
    </div>""", unsafe_allow_html=True)
    if st.button("View Completed", key="btn_erp"):
        st.session_state.filter_status = "sent_to_erp"
        st.session_state.view_idx = None

with c3:
    st.markdown(f"""
    <div class="stat-card stat-except">
        <div class="stat-number">{exc_count}</div>
        <div class="stat-label">Exceptions</div>
    </div>""", unsafe_allow_html=True)
    if st.button("View Exceptions", key="btn_exc"):
        st.session_state.filter_status = "exceptions"
        st.session_state.view_idx = None

with c4:
    st.markdown(f"""
    <div class="stat-card stat-prog">
        <div class="stat-number">{prog_count}</div>
        <div class="stat-label">In Progress</div>
    </div>""", unsafe_allow_html=True)
    if st.button("View In Progress", key="btn_prog"):
        st.session_state.filter_status = "in_progress"
        st.session_state.view_idx = None

# Filter reset
col_reset, _ = st.columns([1, 5])
with col_reset:
    if st.session_state.filter_status != "all":
        if st.button("← Show All"):
            st.session_state.filter_status = "all"
            st.session_state.view_idx = None


# ════════════════════════════════════════════════════════════════════════════
# VIEW MODE — PDF + Edit panel
# ════════════════════════════════════════════════════════════════════════════
if st.session_state.view_idx is not None:
    idx = st.session_state.view_idx
    record = invoices[idx]

    st.markdown('<div class="section-title">Invoice Detail</div>', unsafe_allow_html=True)

    if st.button("← Back to list"):
        st.session_state.view_idx = None
        st.rerun()

    left, right = st.columns([1, 1])

    # ── Left: PDF viewer ──
    with left:
        st.markdown("**PDF Preview**")
        pdf_path = get_pdf_path(record)
        if pdf_path and os.path.exists(pdf_path):
            b64 = pdf_to_base64(pdf_path)
            st.markdown(
                f'<iframe src="data:application/pdf;base64,{b64}" '
                f'width="100%" height="700px" style="border-radius:12px;border:1px solid rgba(255,255,255,0.1)"></iframe>',
                unsafe_allow_html=True,
            )
        else:
            st.info("PDF file not found in data/invoices/. Run Phase 1 again to re-download.")

    # ── Right: Edit panel ──
    with right:
        st.markdown("**Extracted Fields** — Edit any field and click Save")
        status = record["_status"]
        st.markdown(badge_html(status), unsafe_allow_html=True)
        st.markdown("")

        with st.form(key=f"edit_form_{idx}"):
            inv_number   = st.text_input("Invoice Number",   value=record.get("invoice_number")   or "")
            inv_date     = st.text_input("Invoice Date",     value=record.get("invoice_date")     or "")
            cust_addr    = st.text_area("Customer Address",  value=record.get("customer_address") or "", height=100)
            vend_addr    = st.text_area("Vendor Address",    value=record.get("vendor_address")   or "", height=100)
            net_amount   = st.text_input("Net Amount",       value=str(record.get("net_amount")   or ""))
            grand_total  = st.text_input("Grand Total",      value=str(record.get("grand_total")  or ""))

            col_save, col_erp = st.columns(2)
            save_clicked    = col_save.form_submit_button("💾 Save Changes")
            erp_clicked     = col_erp.form_submit_button("✅ Send to ERP", disabled=(status == "sent_to_erp"))

        if save_clicked or erp_clicked:
            # Check which original fields were empty (to detect manual edits)
            was_edited = any([
                inv_number   != (record.get("invoice_number")   or ""),
                inv_date     != (record.get("invoice_date")     or ""),
                cust_addr    != (record.get("customer_address") or ""),
                vend_addr    != (record.get("vendor_address")   or ""),
                str(net_amount)  != str(record.get("net_amount")  or ""),
                str(grand_total) != str(record.get("grand_total") or ""),
            ])

            invoices[idx]["invoice_number"]   = inv_number   or None
            invoices[idx]["invoice_date"]     = inv_date     or None
            invoices[idx]["customer_address"] = cust_addr    or None
            invoices[idx]["vendor_address"]   = vend_addr    or None

            try:
                invoices[idx]["net_amount"]  = float(net_amount)  if net_amount  else None
            except ValueError:
                invoices[idx]["net_amount"]  = net_amount or None
            try:
                invoices[idx]["grand_total"] = float(grand_total) if grand_total else None
            except ValueError:
                invoices[idx]["grand_total"] = grand_total or None

            if was_edited:
                invoices[idx]["_manually_edited"] = True

            # Recompute status
            invoices[idx]["_status"] = compute_status(invoices[idx])

            # Strip internal fields before saving
            to_save = [{k: v for k, v in r.items() if not k.startswith("_")} for r in invoices]
            save_invoices(to_save)

            if erp_clicked and invoices[idx]["_status"] == "sent_to_erp":
                st.success("Sent to ERP successfully!")
            else:
                st.success("Changes saved!")
            st.rerun()

    st.stop()


# ════════════════════════════════════════════════════════════════════════════
# INVOICE TABLE
# ════════════════════════════════════════════════════════════════════════════
status_filter = st.session_state.filter_status
filtered = [i for i in invoices if status_filter == "all" or i["_status"] == status_filter]

label_map = {"all": "All Invoices", "sent_to_erp": "Sent to ERP", "exceptions": "Exceptions", "in_progress": "In Progress"}
st.markdown(f'<div class="section-title">{label_map.get(status_filter, "All Invoices")} ({len(filtered)})</div>', unsafe_allow_html=True)

if not filtered:
    st.info("No invoices found. Run Phase 1 → Phase 2 to process invoices from Gmail.")
else:
    # Table header
    h = st.columns([1.2, 1.2, 1, 2, 2, 1, 1, 1.2, 0.8])
    headers = ["File", "Invoice ID", "Date", "Customer Address", "Vendor Address", "Net Amt", "Grand Total", "Status", "Action"]
    for col, hdr in zip(h, headers):
        col.markdown(f"<span style='color:rgba(255,255,255,0.5);font-size:11px;font-weight:600;letter-spacing:1px;text-transform:uppercase'>{hdr}</span>", unsafe_allow_html=True)

    st.markdown("<hr style='border-color:rgba(255,255,255,0.08);margin:4px 0 8px'>", unsafe_allow_html=True)

    for i, inv in enumerate(filtered):
        # Find original index in full list
        orig_idx = invoices.index(inv)

        cols = st.columns([1.2, 1.2, 1, 2, 2, 1, 1, 1.2, 0.8])

        filename = inv.get("processed_file") or f"invoice_{orig_idx+1}.pdf"
        cols[0].markdown(f"<span style='color:#6bcbff;font-size:13px'>{filename}</span>", unsafe_allow_html=True)
        cols[1].markdown(f"<span style='color:white;font-size:13px'>{inv.get('invoice_number') or '—'}</span>", unsafe_allow_html=True)
        cols[2].markdown(f"<span style='color:white;font-size:13px'>{inv.get('invoice_date') or '—'}</span>", unsafe_allow_html=True)
        cols[3].markdown(f"<span style='color:rgba(255,255,255,0.8);font-size:12px'>{(inv.get('customer_address') or '—')[:60]}</span>", unsafe_allow_html=True)
        cols[4].markdown(f"<span style='color:rgba(255,255,255,0.8);font-size:12px'>{(inv.get('vendor_address') or '—')[:60]}</span>", unsafe_allow_html=True)
        cols[5].markdown(f"<span style='color:white;font-size:13px'>{inv.get('net_amount') or '—'}</span>", unsafe_allow_html=True)
        cols[6].markdown(f"<span style='color:white;font-size:13px'>{inv.get('grand_total') or '—'}</span>", unsafe_allow_html=True)
        cols[7].markdown(badge_html(inv["_status"]), unsafe_allow_html=True)

        if cols[8].button("View", key=f"view_{orig_idx}"):
            st.session_state.view_idx = orig_idx
            st.rerun()

        st.markdown("<hr style='border-color:rgba(255,255,255,0.04);margin:2px 0'>", unsafe_allow_html=True)
