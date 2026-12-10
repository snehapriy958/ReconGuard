"""Measure n-gram feature extraction and LightGBM scoring on fixed candidate subsets."""
import json
import os
import threading
import time
import ctypes
import sys
from pathlib import Path

os.environ["HF_HUB_OFFLINE"] = "1"
os.environ["TRANSFORMERS_OFFLINE"] = "1"
os.environ["RECONGUARD_EMBEDDING_BACKEND"] = "fallback_ngram_hash"
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import joblib
import pandas as pd
from ml.candidate_generation.blocking_v1 import generate_candidates as block_v1
from ml.candidate_generation.blocking_v2 import generate_structural_candidates
from ml.features import group_extractor
from ml.features.group_extractor import build_all_candidate_groups, extract_group_features
from ml.features.embeddings import EmbeddingCache

DATA = ROOT / "data/benchmarks/a2_realistic_seed42_ngram/train"
class PROCESS_MEMORY_COUNTERS(ctypes.Structure):
    _fields_ = [("cb",ctypes.c_ulong),("PageFaultCount",ctypes.c_ulong),
        ("PeakWorkingSetSize",ctypes.c_size_t),("WorkingSetSize",ctypes.c_size_t),
        ("QuotaPeakPagedPoolUsage",ctypes.c_size_t),("QuotaPagedPoolUsage",ctypes.c_size_t),
        ("QuotaPeakNonPagedPoolUsage",ctypes.c_size_t),("QuotaNonPagedPoolUsage",ctypes.c_size_t),
        ("PagefileUsage",ctypes.c_size_t),("PeakPagefileUsage",ctypes.c_size_t)]

def current_rss():
    counters=PROCESS_MEMORY_COUNTERS(); counters.cb=ctypes.sizeof(counters)
    ctypes.windll.kernel32.GetCurrentProcess.restype=ctypes.c_void_p
    ctypes.windll.psapi.GetProcessMemoryInfo.argtypes=[ctypes.c_void_p,ctypes.POINTER(PROCESS_MEMORY_COUNTERS),ctypes.c_ulong]
    handle=ctypes.windll.kernel32.GetCurrentProcess()
    if not ctypes.windll.psapi.GetProcessMemoryInfo(handle,ctypes.byref(counters),counters.cb):
        raise ctypes.WinError()
    return int(counters.WorkingSetSize)

class PeakRSS:
    def __enter__(self):
        self.peak = current_rss()
        self.stop = False
        def sample():
            while not self.stop:
                self.peak = max(self.peak, current_rss())
                time.sleep(.01)
        self.thread = threading.Thread(target=sample, daemon=True); self.thread.start()
        return self
    def __exit__(self, *_):
        self.stop = True; self.thread.join()

def main():
    ledger, settlement = pd.read_csv(DATA / "ledger.csv"), pd.read_csv(DATA / "settlement.csv")
    v1, v2 = block_v1(ledger, settlement), generate_structural_candidates(ledger, settlement)
    groups = build_all_candidate_groups(v1, v2)
    group_extractor.EmbeddingCache = lambda backend_name: EmbeddingCache(
        backend_name, cache_dir=ROOT / "data/benchmarks/.embedding_cache")
    ledger_idx, settlement_idx = ledger.set_index("ledger_id"), settlement.set_index("settlement_id")
    models = {"A2_ngram": joblib.load(ROOT / "models/reconguard_a2_realistic_seed42_ngram.joblib"),
              "A2_MiniLM": joblib.load(ROOT / "models/reconguard_a2_realistic_seed42.joblib")}
    results=[]
    for size in (5000,20000):
        subset=groups[:size]
        with PeakRSS() as peak:
            start=time.perf_counter()
            features, meta=extract_group_features(subset,ledger_idx,settlement_idx,True)
            feature_seconds=time.perf_counter()-start
            x_by_model={}
            score_seconds={}
            for name,bundle in models.items():
                x=features[bundle["feature_cols"]].to_numpy(dtype=float)
                x_by_model[name]=x
                start=time.perf_counter(); bundle["model"].predict_proba(x)
                score_seconds[name]=time.perf_counter()-start
        results.append({"candidate_groups":size,"feature_count":22,"feature_backend":meta["embedding_backend"],
            "feature_extraction_seconds":feature_seconds,"feature_seconds_per_10k":feature_seconds*10000/size,
            "scoring_seconds":score_seconds,"scoring_seconds_per_10k":{k:v*10000/size for k,v in score_seconds.items()},
            "total_seconds":{k:feature_seconds+v for k,v in score_seconds.items()},
            "peak_rss_mb":peak.peak/(1024*1024)})
    total_groups=sum(x["candidate_balance"]["candidate_groups"] for x in
        json.loads((ROOT/"reports/benchmarks/a2_independent_batches.json").read_text())["splits"]
        if x["dataset"]=="realistic")
    unit=results[-1]["feature_extraction_seconds"]/results[-1]["candidate_groups"]
    report={"seed":42,"measured_backend":"fallback_ngram_hash","model_scoring_backends":list(models),
        "candidate_source":"realistic independent train batch; deterministic first rows after blocking",
        "feature_stage_note":"22-feature extraction measured once per size; both model scorers reuse that feature matrix; MiniLM throughput remains a separate feature-backend confound.",
        "results":results,"realistic_20k_transaction_candidate_groups":total_groups,
        "projected_feature_extraction_seconds_for_20k_transactions":unit*total_groups,
        "projection_basis":"linear extrapolation from 20,000-candidate n-gram feature extraction; not an observed full-batch run"}
    out=ROOT/"reports/benchmarks/a2_inference_throughput.json"
    out.write_text(json.dumps(report,indent=2)+"\n",encoding="utf-8")
    print(json.dumps({"report":str(out.relative_to(ROOT)),"results":results,"projected_full_20k_seconds":unit*total_groups}))

if __name__=="__main__": main()
