"""Classify allocation failure by specific evidence; never print raw logs."""
import pathlib,re,sys

RESTRICTIONS={
    "HTTP_AUTH_OR_RATE_LIMIT":r"\b(?:HTTP(?:/\d(?:\.\d)?)?\s*(?:status(?:\s+code)?\s*[:=]?\s*)?|status(?:_code|\s+code)?\s*[:=]\s*)(?:401|403|429)\b|\b401\s+Unauthorized\b|\b403\s+Forbidden\b|\b429\s+Too Many Requests\b",
    "QUOTA_EXHAUSTED":r"\b(?:quota|usage limit|rate limit|compute units?)(?:\s+(?:has|have|is|are|was|were|been))*\s+(?:exceeded|exhausted|reached|depleted|unavailable)\b|\b(?:exceeded|exhausted|reached|out of|no remaining)\s+(?:(?:your|the|available)\s+)?(?:quota|usage limit|rate limit|compute units?)\b|\b(?:RESOURCE_EXHAUSTED|QUOTA_EXCEEDED|RATE_LIMIT_EXCEEDED)\b",
    "ACCESS_DENIED":r"\b(?:permission denied|access denied|invalid_grant|invalid_scope|account (?:is |has been )?(?:suspended|blocked|disabled)|billing (?:is )?(?:disabled|required))\b",
}
AVAILABILITY={
    "SERVICE_UNAVAILABLE":r"\b(?:502|503|504)\b|service unavailable",
    "PRECONDITION_REFUSED":r"\b412\b|precondition failed|allocation refused|TooManyAssignmentsError",
    "NO_GPU_AVAILABLE":r"\bno (?:available (?:gpu|backend|runtime)|backend|gpu)\b|gpu.*not available|insufficient capacity",
    "TRANSPORT":r"connection (?:was lost|reset)|timed? ?out|timeout|ReadTimeout",
}
def classify(raw):
    # Ordinary references to billing, quotas, retry policy or imported
    # exception names are not evidence of an enforced account restriction.
    # The caller separately checks that no assignment remains before switching.
    restrictions=[key for key,pattern in RESTRICTIONS.items() if re.search(pattern,raw,re.I)]
    availability=[key for key,pattern in AVAILABILITY.items() if re.search(pattern,raw,re.I)]
    if restrictions: return "STOP_RESTRICTION",restrictions
    if availability: return "FAILOVER",availability
    return "STOP_UNCLASSIFIED",[]

def decision(raw):
    return classify(raw)[0]

if __name__=="__main__":
    action,evidence=classify(pathlib.Path(sys.argv[1]).read_text(errors="replace"))
    print("COLAB_ALLOCATION_POLICY_EVIDENCE="+(",".join(evidence) or "NONE"),file=sys.stderr,flush=True)
    print(action)
