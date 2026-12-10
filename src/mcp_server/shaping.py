"""Turns raw API responses into small, stable results for the model.

Why: the raw award JSON has hundreds of fields, most empty. Fewer fields means less
context used and fewer things for the model to get wrong.
"""

import re
from datetime import date, datetime
from decimal import Decimal


def cut(value: object, limit: int) -> object:
    """Free text comes from public records and is untrusted, so it is also length-capped."""
    if isinstance(value, str) and len(value) > limit:
        return value[:limit] + "…"
    return value


def clean_html(value: str | None) -> str:
    """Search results mark matches with <strong>; some excerpts end inside a cut tag."""
    text = re.sub(r"<[^>]*>?", "", value or "")
    return " ".join(text.split())


def jsonable(value: object, limit: int) -> object:
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    return cut(value, limit)


def trim_award(detail: dict, limit: int) -> dict:
    contract = detail.get("latest_transaction_contract_data") or {}
    recipient = detail.get("recipient") or {}
    parent = detail.get("parent_award") or {}
    period = detail.get("period_of_performance") or {}
    return {
        "award_id": detail.get("generated_unique_award_id"),
        "piid": detail.get("piid"),
        "type": detail.get("type_description"),
        "description": cut(detail.get("description"), limit),
        "date_signed": detail.get("date_signed"),
        "period_start": period.get("start_date"),
        "period_end": period.get("end_date"),
        "last_modified": period.get("last_modified_date"),
        "total_obligation": detail.get("total_obligation"),
        "ceiling_base_and_all_options": detail.get("base_and_all_options"),
        "vendor_name": recipient.get("recipient_name"),
        "vendor_uei": recipient.get("recipient_uei"),
        "awarding_office": (detail.get("awarding_agency") or {}).get("office_agency_name"),
        "funding_office": (detail.get("funding_agency") or {}).get("office_agency_name"),
        "parent_contract": parent.get("piid"),
        # Links the award to its bid documents (list_documents, search_documents)
        "solicitation_number": contract.get("solicitation_identifier"),
        "naics": contract.get("naics_description"),
        "product_or_service": contract.get("product_or_service_description"),
        "competition": contract.get("extent_competed_description"),
        "offers_received": contract.get("number_of_offers_received"),
        "set_aside": contract.get("type_set_aside_description"),
        "solicitation_procedure": contract.get("solicitation_procedures_description"),
        "pricing_type": contract.get("type_of_contract_pricing_description"),
        "subaward_count": detail.get("subaward_count"),
    }


def trim_transactions(rows: list[dict], limit: int, max_rows: int) -> dict:
    kept = [
        {
            "modification_number": row.get("modification_number"),
            "action_date": row.get("action_date"),
            "action_type": row.get("action_type_description"),
            "amount": row.get("federal_action_obligation"),
            "description": cut(row.get("description"), limit),
        }
        for row in rows[:max_rows]
    ]
    return {
        "transaction_count": len(rows),
        "returned": len(kept),
        "truncated": len(rows) > max_rows,
        "total_amount": round(sum(r.get("federal_action_obligation") or 0 for r in rows), 2),
        "transactions": kept,
    }
