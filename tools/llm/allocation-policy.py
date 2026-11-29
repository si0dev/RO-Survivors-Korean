"""Classify sanitized allocation evidence; never print the provider response."""
import pathlib,re,sys

def decision(raw):
    # Explicit account, access or usage restrictions take precedence over
    # generic transport errors. A bare 412/precondition is ambiguous.
    restricted=r"\b(?:401|403|429)\b|quota|usage.limit|compute.units|resource.exhausted|rate.limit|permission.denied|access.denied|invalid.grant|invalid.scope|TooManyAssignmentsError|suspend|blocked|billing"
    capacity=r"\b(?:502|503|504)\b|service.unavailable|no (?:available (?:gpu|backend|runtime)|backend|gpu)|gpu.*not available|capacity|connection (?:was lost|reset)|timed? ?out|timeout|ReadTimeout"
    if re.search(restricted,raw,re.I): return "STOP_RESTRICTION"
    if re.search(capacity,raw,re.I): return "FAILOVER"
    return "STOP_UNCLASSIFIED"

if __name__=="__main__":
    print(decision(pathlib.Path(sys.argv[1]).read_text(errors="replace")))
