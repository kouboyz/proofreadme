from .models import AllowedFact, Candidate, Fact, Prohibition, Reference


def metric(numerator: int, denominator: int) -> dict:
    return {
        "numerator": numerator,
        "denominator": denominator,
        "rate": numerator / denominator if denominator else None,
    }


def mismatches(fact: Fact, expected: AllowedFact | Prohibition | None) -> list[str]:
    if expected is None:
        return ["unknown_fact"]
    reasons = []
    if fact.evidence_id != expected.evidence_id:
        reasons.append("evidence_mismatch")
    if isinstance(expected, Prohibition):
        return [*reasons, expected.reason]

    for field in ("module", "usage", "relation"):
        if getattr(fact, field) != getattr(expected, field):
            reasons.append(f"{field}_mismatch")

    if (
        fact.relation == expected.relation == "depends_on"
        and fact.subject != fact.object
        and (fact.subject, fact.object) == (expected.object, expected.subject)
    ):
        reasons.append("reversed_dependency")
    else:
        if fact.subject != expected.subject:
            reasons.append("subject_mismatch")
        if fact.object != expected.object:
            reasons.append("object_mismatch")

    # A change between a command and a non-command is a relation mismatch.
    if fact.command and expected.command:
        if fact.command.cwd != expected.command.cwd:
            reasons.append("cwd_mismatch")
        if fact.command.argv != expected.command.argv:
            reasons.append("argv_mismatch")
    return reasons


def score(reference: Reference, candidate: Candidate) -> dict:
    if reference.case_id != candidate.case_id:
        raise ValueError("candidate belongs to another case")

    rules = {rule.id: rule for rule in [*reference.facts, *reference.forbidden]}
    required = set(reference.required_features)
    # Serializing the validated fields preserves argv order and distinct uses of one ID.
    claims = {fact.model_dump_json(): fact for fact in candidate.facts}
    covered = set()
    findings = []
    errors = 0
    for fact in claims.values():
        expected = rules.get(fact.id)
        reasons = mismatches(fact, expected)
        if reasons:
            errors += 1
            findings.extend((fact.id, reason) for reason in reasons)
        elif isinstance(expected, AllowedFact) and expected.feature in required:
            covered.add(expected.feature)

    return {
        "errors": metric(errors, len(claims)),
        "coverage": metric(len(covered), len(required)),
        "covered": sorted(covered),
        "missing": sorted(required - covered),
        "findings": [
            {"id": target, "reason": reason} for target, reason in sorted(findings)
        ],
    }
