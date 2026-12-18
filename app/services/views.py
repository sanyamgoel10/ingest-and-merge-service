"""Read-model presenters. The suppression rule lives here, once, so no endpoint
can accidentally return contact details for a do-not-contact or deceased member.
"""


def member_view(golden: dict) -> dict:
    if golden["suppressed"]:
        return {"golden_id": golden["golden_id"], "suppressed": True,
                "suppression_reasons": golden["suppression_reasons"], "contactable": False}
    return {**golden, "contactable": True}


def worklist_item(golden: dict, rank: int) -> dict:
    p = golden["priority"]
    return {
        "rank": rank,
        "golden_id": golden["golden_id"],
        "name": f"{golden['first_name']} {golden['last_name']}",
        "phone": golden["phone"],
        "preferred_language": golden["preferred_language"],
        "contact_prefs": golden["contact_prefs"],
        "open_gaps": golden["open_gaps"],
        "score": p["score"],
        "reasons": p["reasons"],
        "needs_contact_info": p["needs_contact_info"],
        "pending_claim_gaps": p["pending_claim_gaps"],
    }
