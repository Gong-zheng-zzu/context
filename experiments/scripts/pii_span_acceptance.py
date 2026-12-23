"""Exact typed span evaluation of the real Go detector on cached public labels.

Runs an isolated offline Linux Go process. This is not HTTP/live performance.
Unmappable normalized predictions count as false positives, never disappear.
Raw source text is held in a task-owned temporary input, removed on exit.
"""
from __future__ import annotations
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))

PROFILES = ("regex_only", "asdf", "asdf_casia", "asdf_casia_pccm")
EN_MAP = {"EMAIL":"email", "TEL":"phone", "IDCARD":"id_card", "PASSPORT":"passport", "IP":"ip_address", "SOCIALNUMBER":"ssn", "PASS":"password"}
ZH_MAP = {"phone":"phone", "email":"email", "id_number":"id_card", "bank_card":"bank_card", "passport":"passport"}

def digest(data): return hashlib.sha256(data).hexdigest()

def score(gold, predicted):
    gold = set(tuple(x) for x in gold)
    # Dedup predictions by entity coordinates. Unresolved spans have unique
    # sentinels so every unresolved prediction remains a false positive.
    pred = set((p["type"], p["start"], p["end"]) if p["mapped"] else (p["type"], -i-1, -i-1) for i,p in enumerate(predicted))
    tp = len(gold & pred); fp = len(pred-gold); fn = len(gold-pred)
    return {"tp":tp,"fp":fp,"fn":fn}

def metrics(counts):
    tp, fp, fn = (counts[k] for k in ("tp","fp","fn"))
    return {**dict(counts), "precision":tp/(tp+fp) if tp+fp else None,
            "recall":tp/(tp+fn) if tp+fn else None,
            "f1":2*tp/(2*tp+fp+fn) if 2*tp+fp+fn else None}

def select_samples(path, source, limit, seed):
    rows = list(map(json.loads,path.read_text(encoding="utf8").splitlines()))
    mapping = EN_MAP if source == "openpii_en" else ZH_MAP
    selected=[]; rejected=Counter(); unsupported=Counter()
    order = sorted(enumerate(rows),key=lambda x:digest(f"{seed}:{source}:{x[0]}".encode()))
    for idx,row in order:
        if len(selected)>=limit: break
        text=row["source_text"] if source=="openpii_en" else row["text"]
        entities=row["privacy_mask"] if source=="openpii_en" else row["entities"]
        gold=[]; all_gold=[]; valid=True
        for e in entities:
            label=e.get("label",e.get("type")); value=e.get("value",e.get("text"))
            a,b=e["start"],e["end"]
            if not isinstance(a,int) or not isinstance(b,int) or not 0<=a<b<=len(text) or text[a:b]!=value:
                valid=False; break
            normalized=mapping.get(label,"unsupported:"+label)
            all_gold.append((normalized,a,b))
            if label in mapping: gold.append((normalized,a,b))
            else: unsupported[label]+=1
        if not valid: rejected["gold_offset_mismatch"]+=1; continue
        selected.append({"id":f"{source}:{idx}","source":source,"source_split":row.get("set","unspecified"),"content":text,
                         "content_sha256":digest(text.encode()),"gold":gold,"all_gold":all_gold})
    return selected,{"path":str(path),"sha256":digest(path.read_bytes()),"raw_count":len(rows),"selected":len(selected),
                     "rejected":dict(rejected),"unsupported_labels":dict(unsupported),"selection":"sha256(seed,source,row_index), before detection"}

def run(args):
    root=Path(__file__).resolve().parents[2]
    sources=[("openpii_en", root/"experiments/datasets/external/ai4privacy_openpii/raw/ai4privacy_english_openpii_30k.jsonl"),
             ("pii_bench_zh",root/"experiments/datasets/external/pii_bench_zh/raw/pii_bench_zh.jsonl")]
    samples=[]; manifests={}
    for source,path in sources:
        selected,manifest=select_samples(path,source,args.per_source,args.seed); samples+=selected; manifests[source]=manifest
    out=args.output_dir; out.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="pii-span-acceptance-") as tmp:
        data=Path(tmp)/"input.jsonl"
        data.write_text("".join(json.dumps({"id":r["id"],"content":r["content"]},ensure_ascii=False)+"\n" for r in samples),encoding="utf8")
        cmd=["docker","run","--rm","--network","none","--mount",f"type=bind,source={root},target=/source,readonly",
             "--mount",f"type=bind,source={data},target=/span-input.jsonl,readonly","-e","PII_SPAN_ACCEPTANCE_INPUT=/span-input.jsonl",
             args.image,"sh","-c","mkdir -p /tmp/span-eval; tar -C /source -cf - go.mod go.sum internal pkg config | tar -C /tmp/span-eval -xf -; cd /tmp/span-eval; go test -tags http ./internal/security -run TestPIISpanAcceptanceExport -v -count=1"]
        proc=subprocess.run(cmd,capture_output=True,text=True,encoding="utf8",errors="replace",timeout=600)
        if proc.returncode: raise RuntimeError("isolated Go span exporter failed: "+proc.stderr[-1000:])
        records=[json.loads(line.split("PII_SPAN_RESULT:",1)[1]) for line in proc.stdout.splitlines() if line.startswith("PII_SPAN_RESULT:")]
    expected={(r["id"],p) for r in samples for p in PROFILES}
    if len(records)!=len(expected) or {(r["id"],r["profile"]) for r in records}!=expected: raise ValueError("missing/duplicate detector records")
    lookup={r["id"]:r for r in samples}; totals={}; results=[]
    for source,_ in sources:
        totals[source]={}
        for profile in PROFILES:
            supported=Counter(tp=0,fp=0,fn=0); all_types=Counter(tp=0,fp=0,fn=0); unresolved=0
            for r in records:
                if r["profile"]!=profile or lookup[r["id"]]["source"]!=source: continue
                g=lookup[r["id"]]; supported_pred=[p for p in r["spans"] if p["type"] in set((EN_MAP if source=="openpii_en" else ZH_MAP).values())]
                counts=score(g["gold"],supported_pred); supported.update(counts); all_types.update(score(g["all_gold"],r["spans"]))
                unresolved+=sum(not p["mapped"] for p in r["spans"])
                results.append({**r,"gold_spans":g["all_gold"],"supported_counts":counts})
            totals[source][profile]={"supported_label_micro":metrics(supported),"all_label_micro":metrics(all_types),"unmappable_predictions":unresolved}
    summary={"schema":"pii-span-acceptance-v1","mode":"offline_real_go_engine","seed":args.seed,"evidence_level":"external_label_controlled_result",
             "eligible_for_formal_report":False,"datasets":manifests,"samples":len(samples),"profiles":totals,
             "coordinate_unit":"unicode_codepoints_half_open","matching":"exact typed span; no partial credit; duplicates deduped",
             "limitations":["Public source labels are not independently double-reviewed here.","English IDCARD/TEL formats exceed Chinese regex support; not redefined as negatives.","All-label scores include unsupported entity types as missed gold entities.","No live latency or general privacy guarantee is inferred."]}
    (out/"decisions.jsonl").write_text("".join(json.dumps(r,ensure_ascii=False)+"\n" for r in results),encoding="utf8")
    (out/"summary.json").write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding="utf8")
    (out/"artifact_manifest.json").write_text(json.dumps({p.name:digest(p.read_bytes()) for p in sorted(out.iterdir()) if p.is_file()},indent=2),encoding="utf8")
    print(json.dumps(summary,ensure_ascii=True))

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__); p.add_argument("--output-dir",type=Path,required=True)
    p.add_argument("--per-source",type=int,default=300); p.add_argument("--seed",type=int,default=20261031); p.add_argument("--image",default="context-keeper-test-builder:latest")
    run(p.parse_args())
