import json,os,re,subprocess,time
repo=os.environ["GITHUB_REPOSITORY"]
def api(endpoint,*args):
    return subprocess.check_output(["gh","api",*args,endpoint],text=True)
def matches(r):
    return (r["status"]=="completed" and r["conclusion"]=="failure"
            and re.search(r"smoke",r["name"]+" "+r["path"],re.I) is not None)
def scan():
    pages=json.loads(api(f"repos/{repo}/actions/runs?status=failure&per_page=100","--paginate","--slurp"))
    return {r["id"]:r for p in pages for r in p["workflow_runs"] if matches(r)}
targets=scan()
print(f"SMOKE_FAILURES_FOUND={len(targets)}",flush=True)
deleted=0
for run_id,old in targets.items():
    endpoint=f"repos/{repo}/actions/runs/{run_id}"
    fresh=json.loads(api(endpoint))
    if not matches(fresh) or fresh["run_attempt"]!=old["run_attempt"] or fresh["updated_at"]!=old["updated_at"]:
        raise RuntimeError("Smoke run changed during cleanup")
    api(endpoint,"--method","DELETE")
    deleted+=1
    time.sleep(1)
remaining=scan()
print(f"SMOKE_FAILURES_DELETED={deleted} REMAINING={len(remaining)}",flush=True)
if remaining: raise SystemExit(1)
