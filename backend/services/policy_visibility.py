"""Hide saved policy-check text from people who may not read the policy it came from.

A policy check is run with the runner's access and then saved, so a later viewer may be allowed
to see less. They keep each result and the field checked, but not the policy text.
"""
from sqlalchemy.orm import Session

from app.models.policy import Policy
from app.models.policy_validation import PolicyValidationRun
from services.policy_retrieval import readable_classifications

RESTRICTED_TITLE = "Restricted policy check"
RESTRICTED_NOTE = "Restricted: this is based on a policy you do not have access to."


def can_read_legacy_validation(db: Session | None, result, organization_id: str, role: str) -> bool:
    """Verify the policy behind a saved legacy result before exposing any of it."""
    get = result.get if isinstance(result, dict) else lambda key, default=None: getattr(result, key, default)
    policy_id = get("policy_id")
    if not policy_id:
        # A deleted policy may have cleared the FK. Only the known baseline is safe.
        evidence = get("evidence") or []
        return bool(evidence) and not get("policy_version") and all(
            isinstance(item, dict) and item.get("source") == "Default Baseline Rules"
            for item in evidence
        ) and not any(
            isinstance(issue, dict) and str(issue.get("rule", "")).startswith("POLICY_")
            for issue in (get("issues") or [])
        )
    if db is None or not organization_id:
        return False
    return db.query(Policy.id).filter(
        Policy.id == policy_id,
        Policy.organization_id == organization_id,
        Policy.classification.in_(readable_classifications(role)),
    ).first() is not None


def visible_policy_run(db: Session, run: PolicyValidationRun, role: str) -> dict:
    """Return the run's summary, policy versions and findings as this role may see them."""
    findings = [
        {
            "id": f.id, "status": f.status, "requirement": f.requirement, "explanation": f.explanation,
            "field_name": f.field_name, "document_value": f.document_value, "confidence": f.confidence,
            "source_references": list(f.source_references or []),
        }
        for f in run.findings
    ]
    versions = list(run.policy_versions or [])
    used = {item.get("policy_id") for item in versions}
    used |= {ref.get("policy_id") for f in findings for ref in f["source_references"]}
    used.discard(None)
    readable = {
        policy_id
        for (policy_id,) in db.query(Policy.id).filter(
            Policy.id.in_(used),
            Policy.organization_id == run.organization_id,
            Policy.classification.in_(readable_classifications(role)),
        )
    } if used else set()
    if used <= readable:
        return {"summary": run.summary, "policy_versions": versions, "findings": findings}

    def safe(reference: dict) -> bool:
        return reference.get("reference_type") == "DOCUMENT" or reference.get("policy_id") in readable

    for finding in findings:
        # Anything not clearly from readable sources may repeat the hidden policy, so it is hidden too.
        if not finding["source_references"] or not all(safe(ref) for ref in finding["source_references"]):
            finding.update(requirement=RESTRICTED_TITLE, explanation=RESTRICTED_NOTE, source_references=[])
    return {
        "summary": RESTRICTED_NOTE,
        "policy_versions": [item for item in versions if item.get("policy_id") in readable],
        "findings": findings,
    }
