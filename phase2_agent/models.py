from pydantic import BaseModel, Field
from typing import Optional, Literal


class InvoiceData(BaseModel):
    """Pydantic model representing extracted invoice fields and processing status."""

    invoice_number: Optional[str] = Field(None, description="The unique invoice ID or reference number")
    invoice_date: Optional[str] = Field(None, description="The date printed on the invoice (any format)")
    customer_address: Optional[str] = Field(None, description="The bill-to / customer address")
    vendor_address: Optional[str] = Field(None, description="The seller / vendor address")
    net_amount: Optional[float] = Field(None, description="Net amount before tax, as a float")
    grand_total: Optional[float] = Field(None, description="Final total amount due, as a float")

    # Metadata fields (set by runner, not extracted by LLM)
    document_type: str = Field(default="Invoice", description="Document classification result")
    status: str = Field(default="pending", description="Processing status: sent_to_erp | exceptions | in_progress | pending")
    processed_file: Optional[str] = Field(None, description="Original PDF filename")

    def compute_status(self) -> str:
        """
        Determines the processing status based on field completeness.
        - sent_to_erp  → all 6 core fields are present
        - exceptions   → one or more fields are missing
        """
        core_fields = [
            self.invoice_number,
            self.invoice_date,
            self.customer_address,
            self.vendor_address,
            self.net_amount,
            self.grand_total,
        ]
        if all(f is not None for f in core_fields):
            return "sent_to_erp"
        return "exceptions"
