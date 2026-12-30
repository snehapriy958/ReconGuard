import type { DecisionDetail } from "@/lib/api-types";
import { ConfidenceCard } from "./confidence-card";
import { EvidenceSummary } from "./evidence-summary";
import { EvidenceBreakdown } from "./evidence-breakdown";
import { RawRecordComparison, WhatChanged } from "./record-comparison";
import { OperationalRiskCard } from "./operational-risk-card";

export function DecisionEvidence({ decision }: { decision: DecisionDetail }) {
  return <>
    {decision.all_features ? <EvidenceBreakdown features={decision.all_features} /> :
      <p className="rounded-lg border border-slate-200 bg-white p-6 text-sm text-slate-500">
        Detailed technical evidence is not available for this decision right now.
      </p>}
    <ConfidenceCard probability={decision.probability} decision={decision.decision} thresholds={decision.thresholds} />
    <EvidenceSummary evidence={decision.evidence} />
    <RawRecordComparison relationshipType={decision.relationship_type}
      ledgerIds={decision.ledger_record_ids} settlementIds={decision.settlement_record_ids}
      ledgerRecords={decision.ledger_records} settlementRecords={decision.settlement_records} />
    <WhatChanged ledgerRecords={decision.ledger_records} settlementRecords={decision.settlement_records} />
    <OperationalRiskCard riskFlags={decision.risk_flags} explanations={decision.risk_flag_explanations} />
  </>;
}
