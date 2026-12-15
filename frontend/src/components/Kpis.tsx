import { AlertTriangle, ArrowLeftRight, Briefcase, Flag, Target } from "lucide-react";
import type { ReactNode } from "react";
import type { Kpi } from "../data/types";
import { formatDelta } from "../lib/format";
import { NotAvailableCard } from "./LedgerPanels";

const icons = { volume: ArrowLeftRight, flag: Flag, alert: AlertTriangle, case: Briefcase, target: Target };
const tones = { volume: "teal", flag: "amber", alert: "red", case: "blue", target: "teal" } as const;

/** Green when the move is good for the business, red when bad, grey when neither or unknown. */
export function deltaTone(kpi: Pick<Kpi, "delta" | "higherIsBetter">): "good" | "bad" | "neutral" {
  if (kpi.delta === null || kpi.higherIsBetter === null) return "neutral";
  return kpi.delta >= 0 === kpi.higherIsBetter ? "good" : "bad";
}

export function Kpis({ kpis, label = "Key metrics", showDelta = true, unavailable = [], children }: {
  kpis: Kpi[]; label?: string; showDelta?: boolean; unavailable?: string[]; children?: ReactNode;
}) {
  return (
    <section className="kpis" aria-label={label}>
      {kpis.map((k) => {
        if (unavailable.includes(k.id)) return <NotAvailableCard key={k.id} title={k.label} />;
        const Icon = icons[k.icon];
        return (
          <div className="card kpi" key={k.id}>
            <div className="kpi-head">
              <span className="kpi-label">{k.label}</span>
              <span className={`kpi-icon ${tones[k.icon]}`}><Icon size={13} /></span>
            </div>
            <div className="kpi-body">
              <span className="kpi-value">{k.value}</span>
              {showDelta && <span className="kpi-meta">
                <span className={`delta ${deltaTone(k)}`}>{k.delta === null ? "no prior data" : formatDelta(k.delta, k.deltaUnit)}</span>
                <span className="kpi-sub">{k.sub}</span>
              </span>}
            </div>
          </div>
        );
      })}
      {children}
    </section>
  );
}
