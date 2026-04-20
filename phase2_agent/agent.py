"""
ADK Agent definitions for invoice processing.
Single-agent design — Groq/LLaMA does not reliably support ADK's
internal transfer_to_agent mechanism for sub-agent delegation.

The single orchestrator_agent handles the full pipeline:
  classify → extract → save
"""

from google.adk.agents import Agent

from tools import classify_document, extract_invoice_fields, save_invoice_record
from prompts import ORCHESTRATOR_INSTRUCTION

# Groq model via LiteLLM
GROQ_MODEL = "groq/llama-3.3-70b-versatile"

# Single agent with all 3 tools
orchestrator_agent = Agent(
    name="invoice_orchestrator",
    model=GROQ_MODEL,
    instruction=ORCHESTRATOR_INSTRUCTION,
    tools=[classify_document, extract_invoice_fields, save_invoice_record],
)
