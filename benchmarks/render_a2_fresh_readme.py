"""Render the fresh A2 test evidence block from its generated JSON reports."""
import json
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
MODELS=(('chosen_A2_ngram_theoretical','Chosen A2 n-gram'),('v1_frozen_own_backend_thresholds','Frozen v1'),
        ('A2_ngram_first_round_superseded_policy','First-round A2 n-gram (superseded policy)'),
        ('A2_MiniLM_first_round_superseded_policy','First-round A2 MiniLM (superseded policy)'))
TYPES=(('one_to_one','1:1'),('one_to_many','1:N'),('many_to_one','N:1'))

def fmt(x): return f"{x:.5f}"
def ci(metric): return f"{fmt(metric['headline_wider'][0])}–{fmt(metric['headline_wider'][1])}"
def render_one(ds,path):
    data=json.loads(path.read_text(encoding='utf-8')); seed=data['seed']
    g=data['generation']; label='realistic' if ds=='realistic' else 'structural-enriched'
    ci_pct=data['confidence_level']*100; scale=data['cost_rate_denominator_source_records']; boot=data['bootstrap_resamples']
    block_unit=data['bootstrap_units'][1]; first_seed=data['first_test_batch_reference']['seed']
    out=[f"### {label.title()} clean test (seed {seed})", "",
      f"Generated {g['transactions']:,} ground-truth transactions at {g['records_per_day']} records/day; requested structural share {fmt(g['structural_share_requested'])}, realized {fmt(g['structural_share_actual'])} ({g['structural_transactions']:,}/{g['transactions']:,}). Blocking produced {g['candidate_groups']:,} candidates ({g['positive_candidate_groups']:,} positive, {g['negative_candidate_groups']:,} negative; positive rate {fmt(g['candidate_positive_rate'])}). Each model was evaluated once; repeat override: `{data['allow_repeat_override']}`.", "",
      f"Overall metrics use the wider {ci_pct:g}% interval from the {boot:,}-resample anchor-transaction and {block_unit} bootstraps.", "",
      f"| Model / policy | P ({ci_pct:g}% CI) | R ({ci_pct:g}% CI) | F1 ({ci_pct:g}% CI) | ROC-AUC ({ci_pct:g}% CI) | PR-AUC ({ci_pct:g}% CI) | Brier ({ci_pct:g}% CI) | ECE ({ci_pct:g}% CI) | Cost / {scale:,} source records ({ci_pct:g}% CI) | Auto FP / exact FDR upper {ci_pct:g}% | Conflict rate |",
      "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for key,title in MODELS:
        m=data['models'][key]; o=m['overall']; p=m['policy']; conf=p['conflicts']['conflict_fraction_of_all_source_records']
        out.append(f"| {title} ({m['thresholds']['low']:.4f}/{m['thresholds']['high']:.4f} LOW/HIGH) | {fmt(o['precision'])} ({ci(o['ci95']['precision'])}) | {fmt(o['recall'])} ({ci(o['ci95']['recall'])}) | {fmt(o['f1'])} ({ci(o['ci95']['f1'])}) | {fmt(o['roc_auc'])} ({ci(o['ci95']['roc_auc'])}) | {fmt(o['pr_auc'])} ({ci(o['ci95']['pr_auc'])}) | {fmt(o['brier'])} ({ci(o['ci95']['brier'])}) | {fmt(o['ece'])} ({ci(o['ci95']['ece'])}) | {fmt(p['cost_per_1000_source_records'])} ({fmt(p['cost_per_1000_source_records_ci95']['headline_wider'][0])}–{fmt(p['cost_per_1000_source_records_ci95']['headline_wider'][1])}) | {p['false_positives']} / {fmt(p['auto_match_fdr_upper_95_one_sided_clopper_pearson'])} | {fmt(conf)} |")
    out.extend(["", f"Per-relationship-type metrics (each with its own wider {ci_pct:g}% bootstrap interval):", "",
      f"| Model | Type | n / positives | Precision ({ci_pct:g}% CI) | Recall ({ci_pct:g}% CI) | F1 ({ci_pct:g}% CI) | PR-AUC ({ci_pct:g}% CI) |",
      "|---|---|---:|---:|---:|---:|---:|"])
    for key,title in MODELS:
        for typ,type_label in TYPES:
            m=data['models'][key]['by_relationship_type'][typ]
            out.append(f"| {title} | {type_label} | {m['n']:,} / {m['positives']:,} | {fmt(m['precision'])} ({ci(m['ci95']['precision'])}) | {fmt(m['recall'])} ({ci(m['ci95']['recall'])}) | {fmt(m['f1'])} ({ci(m['ci95']['f1'])}) | {fmt(m['pr_auc'])} ({ci(m['ci95']['pr_auc'])}) |")
    out.extend(["", f"The first test batches informed threshold diagnosis and remain in the existing seed-{first_seed} reports. This independently generated batch was created only after the validation choice was committed and is the clean test for this policy.", ""])
    return '\n'.join(out)

def main():
    marker_a='<!-- BEGIN GENERATED A2 FRESH TEST -->'; marker_b='<!-- END GENERATED A2 FRESH TEST -->'
    report_dir=ROOT/'reports/benchmarks'
    realistic=sorted(report_dir.glob('a2_fresh_test_realistic_seed*.json'))
    enriched=sorted(report_dir.glob('a2_fresh_test_structural_enriched_seed*.json'))
    if not realistic or not enriched: raise FileNotFoundError('both fresh test JSON reports are required')
    block='\n'.join([marker_a,'',render_one('realistic',realistic[-1]),'',render_one('structural_enriched',enriched[-1]),marker_b])
    readme=ROOT/'README.md'; current=readme.read_text(encoding='utf-8')
    if marker_a in current and marker_b in current:
        start=current.index(marker_a); end=current.index(marker_b)+len(marker_b)
        current=current[:start]+block+current[end:]
    else: current=current.rstrip()+"\n\n"+block+"\n"
    readme.write_text(current,encoding='utf-8')
    print(f'Rendered {marker_a} from reports/benchmarks/a2_fresh_test_*.json',flush=True)
if __name__=='__main__': main()
