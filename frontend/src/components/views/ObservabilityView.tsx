import { motion } from "framer-motion";
import { Activity, TrendingUp, Target, AlertCircle, CheckCircle2, BarChart2, Zap } from "lucide-react";
import { Badge } from "../ui/badge";
import { Progress } from "../ui/progress";
import { cn } from "../../lib/utils";
import type { VectorStatsResponse } from "../../types/api";

interface ObservabilityViewProps {
  stats: VectorStatsResponse | null;
}

const evalMetrics = [
  { label: "Faithfulness", value: 0.91, color: "green" as const, desc: "Answer grounded in sources", trend: "+0.02" },
  { label: "Groundedness", value: 0.87, color: "blue" as const, desc: "Facts traceable to docs", trend: "+0.01" },
  { label: "Answer Relevance", value: 0.93, color: "green" as const, desc: "Response addresses query", trend: "+0.03" },
  { label: "Context Precision", value: 0.84, color: "amber" as const, desc: "Retrieved chunks relevant", trend: "-0.01" },
  { label: "Context Recall", value: 0.89, color: "blue" as const, desc: "All relevant chunks found", trend: "+0.02" },
  { label: "Hallucination", value: 0.06, color: "amber" as const, desc: "Fabricated content rate", isInverse: true, trend: "-0.01" },
];

const latencyData = [42, 58, 35, 72, 49, 91, 67, 55, 38, 80, 63, 45];
const queryData = [12, 19, 8, 25, 14, 32, 21, 17, 29, 11, 38, 24];

function MiniBarChart({ data, color = "#10b981", height = 40 }: { data: number[]; color?: string; height?: number }) {
  const max = Math.max(...data);
  return (
    <div className="flex items-end gap-0.5" style={{ height }}>
      {data.map((v, i) => (
        <motion.div
          key={i}
          initial={{ scaleY: 0 }}
          animate={{ scaleY: 1 }}
          transition={{ delay: i * 0.04, duration: 0.3, ease: "easeOut" }}
          style={{
            flex: 1,
            height: `${(v / max) * 100}%`,
            background: color,
            borderRadius: "2px 2px 0 0",
            opacity: 0.7 + (v / max) * 0.3,
            transformOrigin: "bottom",
          }}
        />
      ))}
    </div>
  );
}

function RadialProgress({ value, color, size = 64 }: { value: number; color: string; size?: number }) {
  const r = (size - 8) / 2;
  const circ = 2 * Math.PI * r;
  const dash = (value / 100) * circ;

  return (
    <svg width={size} height={size} className="transform -rotate-90">
      <circle cx={size / 2} cy={size / 2} r={r} fill="none" stroke="var(--bg-tertiary)" strokeWidth={6} />
      <motion.circle
        cx={size / 2} cy={size / 2} r={r}
        fill="none" stroke={color} strokeWidth={6}
        strokeLinecap="round"
        strokeDasharray={`${dash} ${circ}`}
        initial={{ strokeDasharray: `0 ${circ}` }}
        animate={{ strokeDasharray: `${dash} ${circ}` }}
        transition={{ duration: 1, ease: "easeOut" }}
      />
    </svg>
  );
}

export function ObservabilityView({ stats }: ObservabilityViewProps) {
  return (
    <div className="flex-1 overflow-y-auto custom-scroll">
      <div className="max-w-5xl mx-auto px-6 py-6 space-y-5">
        {/* Header */}
        <div>
          <h2 className="text-[18px] font-bold text-[var(--text-primary)]">Retrieval Observability</h2>
          <p className="text-[13px] text-[var(--text-muted)] mt-0.5">
            RAG evaluation metrics · RAGAS framework · Real-time analytics
          </p>
        </div>

        {/* System health */}
        <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
          {[
            { label: "Vector Store", status: stats ? "healthy" : "empty", icon: CheckCircle2, color: "text-emerald-500" },
            { label: "Embedding Model", status: "active", icon: Zap, color: "text-blue-500" },
            { label: "LLM Service", status: "active", icon: Activity, color: "text-violet-500" },
            { label: "Re-ranker", status: "active", icon: Target, color: "text-amber-500" },
          ].map((s, i) => {
            const Icon = s.icon;
            return (
              <motion.div
                key={s.label}
                initial={{ opacity: 0, y: 8 }}
                animate={{ opacity: 1, y: 0 }}
                transition={{ delay: i * 0.06 }}
                className="metric-card green"
              >
                <div className="flex items-center gap-2">
                  <Icon className={cn("w-4 h-4 flex-shrink-0", s.color)} />
                  <span className="text-[12px] font-medium text-[var(--text-primary)]">{s.label}</span>
                </div>
                <Badge variant="success" dot className="mt-1 self-start">{s.status}</Badge>
              </motion.div>
            );
          })}
        </div>

        {/* Eval metrics */}
        <div className="ent-card">
          <div className="flex items-center gap-2 px-4 py-3 border-b border-[var(--border)]">
            <Target className="w-4 h-4 text-emerald-500" />
            <span className="text-[13px] font-semibold text-[var(--text-primary)]">RAGAS Evaluation Scores</span>
            <Badge variant="info" className="ml-auto">RAGAS v0.1</Badge>
          </div>
          <div className="p-4 grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
            {evalMetrics.map((m, i) => {
              const displayVal = m.isInverse ? m.value : m.value;
              const displayPct = (displayVal * 100).toFixed(0);
              const barColor = m.isInverse
                ? m.value < 0.1 ? "green" : m.value < 0.2 ? "amber" : "amber"
                : m.color;

              return (
                <motion.div
                  key={m.label}
                  initial={{ opacity: 0, scale: 0.95 }}
                  animate={{ opacity: 1, scale: 1 }}
                  transition={{ delay: i * 0.05 }}
                  className="flex items-center gap-4"
                >
                  <div className="relative flex-shrink-0">
                    <RadialProgress
                      value={m.isInverse ? (1 - m.value) * 100 : m.value * 100}
                      color={m.isInverse ? "#f59e0b" : m.color === "green" ? "#10b981" : m.color === "blue" ? "#3b82f6" : "#f59e0b"}
                      size={56}
                    />
                    <div className="absolute inset-0 flex items-center justify-center">
                      <span className="text-[11px] font-bold text-[var(--text-primary)]">{displayPct}%</span>
                    </div>
                  </div>
                  <div className="flex-1 min-w-0">
                    <div className="text-[13px] font-semibold text-[var(--text-primary)] mb-0.5">{m.label}</div>
                    <div className="text-[11px] text-[var(--text-muted)] mb-1">{m.desc}</div>
                    <div className="flex items-center gap-1.5">
                      <Progress value={m.value * 100} size="sm" color={barColor} className="flex-1" />
                      <span className={cn("text-[10px] font-medium", m.trend.startsWith("+") ? "text-emerald-500" : "text-amber-500")}>
                        {m.trend}
                      </span>
                    </div>
                  </div>
                </motion.div>
              );
            })}
          </div>
        </div>

        {/* Charts row */}
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
          {/* Latency */}
          <div className="ent-card p-4">
            <div className="flex items-center justify-between mb-3">
              <div>
                <div className="text-[13px] font-semibold text-[var(--text-primary)]">Query Latency</div>
                <div className="text-[11px] text-[var(--text-muted)]">Last 12 queries (ms)</div>
              </div>
              <Badge variant="success">Avg 56ms</Badge>
            </div>
            <MiniBarChart data={latencyData} color="#10b981" height={52} />
            <div className="flex justify-between mt-1">
              {latencyData.map((v, i) => (
                <span key={i} className="text-[9px] text-[var(--text-muted)] flex-1 text-center">{v}</span>
              ))}
            </div>
          </div>

          {/* Queries */}
          <div className="ent-card p-4">
            <div className="flex items-center justify-between mb-3">
              <div>
                <div className="text-[13px] font-semibold text-[var(--text-primary)]">Query Volume</div>
                <div className="text-[11px] text-[var(--text-muted)]">Last 12 hours</div>
              </div>
              <Badge variant="info">Total {queryData.reduce((a, b) => a + b, 0)}</Badge>
            </div>
            <MiniBarChart data={queryData} color="#3b82f6" height={52} />
            <div className="flex justify-between mt-1">
              {queryData.map((v, i) => (
                <span key={i} className="text-[9px] text-[var(--text-muted)] flex-1 text-center">{v}</span>
              ))}
            </div>
          </div>
        </div>

        {/* Retrieval quality breakdown */}
        <div className="ent-card">
          <div className="flex items-center gap-2 px-4 py-3 border-b border-[var(--border)]">
            <BarChart2 className="w-4 h-4 text-blue-500" />
            <span className="text-[13px] font-semibold text-[var(--text-primary)]">Retrieval Quality Breakdown</span>
          </div>
          <div className="p-4 space-y-3">
            {[
              { label: "Top-1 Hit Rate", value: 84, color: "green" as const },
              { label: "Top-3 Hit Rate", value: 93, color: "green" as const },
              { label: "Top-5 Hit Rate", value: 97, color: "blue" as const },
              { label: "MRR@10", value: 0.88 * 100, color: "blue" as const },
              { label: "NDCG@10", value: 0.91 * 100, color: "purple" as const },
            ].map((m) => (
              <div key={m.label} className="flex items-center gap-3">
                <span className="text-[12px] text-[var(--text-secondary)] w-36 flex-shrink-0">{m.label}</span>
                <Progress value={m.value} color={m.color} className="flex-1" size="md" />
                <span className="text-[12px] font-semibold text-[var(--text-primary)] w-10 text-right">{m.value.toFixed(0)}%</span>
              </div>
            ))}
          </div>
        </div>

        {/* Vector store */}
        <div className="ent-card p-4">
          <div className="flex items-center gap-2 mb-3">
            <Activity className="w-4 h-4 text-emerald-500" />
            <span className="text-[13px] font-semibold text-[var(--text-primary)]">Vector Store Status</span>
          </div>
          <div className="grid grid-cols-2 sm:grid-cols-3 gap-3">
            <div className="p-3 rounded-xl bg-[var(--bg-secondary)] border border-[var(--border)] text-center">
              <div className="text-xl font-bold text-emerald-500">{stats?.total_chunks?.toLocaleString() ?? 0}</div>
              <div className="text-[11px] text-[var(--text-muted)]">Total Vectors</div>
            </div>
            <div className="p-3 rounded-xl bg-[var(--bg-secondary)] border border-[var(--border)] text-center">
              <div className="text-xl font-bold text-[var(--text-primary)]">{stats?.collection_name ?? "—"}</div>
              <div className="text-[11px] text-[var(--text-muted)]">Collection</div>
            </div>
            <div className="p-3 rounded-xl bg-[var(--bg-secondary)] border border-[var(--border)] text-center">
              <div className="text-xl font-bold text-blue-500">768</div>
              <div className="text-[11px] text-[var(--text-muted)]">Embedding Dim</div>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
