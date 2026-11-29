"""Storage-only comparison on Kaggle, independent of accelerator availability."""
import os,pathlib,time,hashlib,json,shutil,tempfile,subprocess
from collections import defaultdict
def emit(**v):print(json.dumps(v,ensure_ascii=False),flush=True)
def advise(f):
    try:
        os.posix_fadvise(f.fileno(),0,0,os.POSIX_FADV_DONTNEED)
        return True
    except (AttributeError,OSError):return False
def measure(src,dst=None,hashing=False):
    start=time.monotonic();size=0;h=hashlib.sha256() if hashing else None
    with src.open("rb") as f:
        advised=advise(f)
        out=dst.open("xb") if dst else None
        try:
            while data:=f.read(8*1024*1024):
                size+=len(data)
                if h:h.update(data)
                if out:out.write(data)
        finally:
            if out:out.close()
    return {"seconds":round(time.monotonic()-start,3),"bytes":size,"sha256":h.hexdigest() if h else None,"cache_drop_advisory":advised}
def run():
    start=time.monotonic()
    base=pathlib.Path("/tmp")
    expected=EXPECTED_MODELS
    assert len(expected)==3,"EXPECTED_THREE_MODELS"
    total=sum(a["size"] for m in expected for a in m["assets"] if a["kind"]=="model")
    free=shutil.disk_usage(base).free
    emit(disk_free_bytes=free,required_bytes=total,filesystems=subprocess.run(["df","-T","/kaggle/input",str(base)],capture_output=True,text=True).stdout)
    assert free>total+1024**3,"DISK_SPACE_INSUFFICIENT"
    paths=[]
    for m in expected:
        found=list(pathlib.Path("/kaggle/input").rglob("ro-cache-"+m["group"]+".json"))
        assert len(found)==1,"CACHE_MANIFEST_MISSING"
        assert json.loads(found[0].read_text())=={k:v for k,v in m.items() if k!="ref"},"CACHE_MANIFEST_MISMATCH"
        for a in m["assets"]:
            if a["kind"]!="model":continue
            p=found[0].parent/a["file"]
            assert p.stat().st_size==a["size"],"MODEL_SIZE_MISMATCH"
            paths.append((a,p))
    assert len(paths)==3
    rows=[]
    with tempfile.TemporaryDirectory(prefix="ro-io-",dir=base) as temp:
        for a,p in paths:
            emit(phase="direct_hash",model=a["name"])
            dh=measure(p,hashing=True)
            assert dh["sha256"]==a["sha256"] and dh["bytes"]==a["size"],"DIRECT_HASH_MISMATCH"
            emit(phase="direct_read",model=a["name"])
            dr=measure(p)
            emit(phase="copy_hash",model=a["name"])
            dest=pathlib.Path(temp)/a["file"]
            cp=measure(p,dest,hashing=True)
            assert cp["sha256"]==a["sha256"] and cp["bytes"]==dest.stat().st_size==a["size"],"COPY_HASH_MISMATCH"
            emit(phase="local_read",model=a["name"])
            lr=measure(dest)
            assert dr["bytes"]==lr["bytes"]==a["size"]
            row={"model":a["name"],"bytes":a["size"],"direct_hash":dh,"direct_read":dr,"copy_hash":cp,"local_read":lr}
            rows.append(row);emit(io_result=row)
    sums={k:round(sum(r[k]["seconds"] for r in rows),3) for k in ("direct_hash","direct_read","copy_hash","local_read")}
    report={"run_id":EXPECTED_RUN,"kind":"kaggle_cpu_storage_only","models":rows,"totals":sums,"direct_path_seconds":round(sums["direct_hash"]+sums["direct_read"],3),"local_path_seconds":round(sums["copy_hash"]+sums["local_read"],3),"elapsed_seconds":round(time.monotonic()-start,3)}
    pathlib.Path("/kaggle/working/ro-kaggle-io-report.json").write_text(json.dumps(report))
    emit(io_summary=report)
run()
