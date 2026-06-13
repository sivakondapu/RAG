import { motion, AnimatePresence } from "framer-motion";
import { X, FileText, GitBranch, Bot, BarChart2, ExternalLink, Star } from "lucide-react";
import { Badge } from "../ui/badge";
import type { SourceReference, VectorStatsResponse } from "../../types/api";
import { cn } from "../../lib/utils";

export type RightTab = "sources" | "retrieval" | "agents" | "metrics";

const tabs: { id: RightTab; label: string; icon: React.ElementType }[] = [
  { id: "sources", label: "Sources", icon: FileText },
  { id: "retrieval", label: "Retrieval", icon: GitBranch },
  { id: "agents", label: "Agents", icon: Bot },
  { id: "metrics", label: "Metrics", icon: BarChart2 },
];

const mockAgents = [
  { name: "Router Agent", status: "active", latency: "12ms", calls: 48 },
  { name: "HR Agent", status: "active", latency: "84ms", calls: 22 },
  { name: "Retrieval Agent", status: "active", latency: "210ms", calls: 76 },
  { name: "Graph Agent", status: "idle", latency: "—", calls: 8 },
  { name: "Eval Agent", status: "idle", latency: "—", calls: 15 },
];

interface RightPanelProps {
  activeTab: RightTab;
  onTabChange: (t: RightTab) => void;
  sources: SourceReference[];
  isOpen: boolean;
  onClose: () => void;
  stats: VectorStatsResponse | null;
  isLoading: boolean;
  llmMode: string;
}

export function RightPanel({ activeTab, onTabChange, sources, isOpen, onClose, stats, isLoading, llmMode }: RightPanelProps) {
  return (
    <AnimatePresence>
      {isOpen && (
        <motion.aside
          initial={{ width: 0, opacity: 0 }}
          animate={{ width: 280, opacity: 1 }}
          exit={{ width: 0, opacity: 0 }}
          transition={{ duration: 0.22, ease: [0.4, 0, 0.2, 1] }}
          className="flex flex-col h-full bg-[var(--bg-surface)] border-l border-[var(--border)] overflow-hidden flex-shrink-0"
        >
          {/* Header */}
          <div className="flex items-center justify-between px-4 py-3 border-b border-[var(--border)] flex-shrink-0">
            <span className="text-[13px] font-semibold text-[var(--text-primary)]">Context</span>
            <button onClick={onClose} className="w-6 h-6 rounded-md flex items-center justify-center text-[var(--text-muted)] hover:bg-[var(--bg-secondary)] transition-colors">
              <X className="w-3.5 h-3.5" />
            </button>
          </div>

          {/* Tabs */}
          <div className="flex border-b border-[var(--border)] flex-shrink-0">
            {tabs.map((tab) => {
              const Icon = tab.icon;
              const active = activeTab === tab.id;
              return (
                <button
                  key={tab.id}
                  onClick={() => onTabChange(tab.id)}
                  className={cn(
                    "flex-1 flex flex-col items-center gap-1 py-2 text-[10px] font-medium transition-colors border-b-2",
                    active
                      ? "border-emerald-500 text-emerald-600 dark:text-emerald-400"
                      : "border-transparent text-[var(--text-muted)] hover:text-[var(--text-secondary)]"
                  )}
                >
                  <Icon className="w-3.5 h-3.5" />
                  {tab.label}
                </button>
              );
            })}
          </div>

          {/* Content */}
          <div className="flex-1 overflow-y-auto custom-scroll p-3">
            {activeTab === "sources" && <SourcesTab sources={sources} isLoading={isLoading} />}
            {activeTab === "retrieval" && <RetrievalTab sources={sources} />}
            {activeTab === "agents" && <AgentsTab />}
            {activeTab === "metrics" && <MetricsTab stats={stats} llmMode={llmMode} />}
          </div>
        </motion.aside>
      )}
    </AnimatePresence>
  );
}

function SourcesTab({ sources, isLoading }: { sources: SourceReference[]; isLoading: boolean }) {
  if (isLoading) {
    return (
      <div className="space-y-2">
        {[1, 2, 3].map((i) => (
          <div key={i} className="skeleton h-16 rounded-lg" />
        ))}
      </div>
    );
  }
  if (sources.length === 0) {
    return (
      <div className="text-center py-8">
        <FileText className="w-8 h-8 mx-auto text-[var(--text-muted)] mb-2" />
        <p className="text-[12px] text-[var(--text-muted)]">Ask a question to see sources</p>
      </div>
    );
  }
  return (
    <div className="space-y-2">
      {sources.map((src, i) => (
        <motion.div
          key={i}
          initial={{ opacity: 0, y: 4 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ delay: i * 0.06 }}
          className="p-3 rounded-xl bg-[var(--bg-secondary)] border border-[var(--border)] cursor-pointer hover:border-emerald-300 dark:hover:border-emerald-700 transition-colors group"
        >
          <div className="flex items-start justify-between gap-2 mb-1.5">
            <span className="text-[11px] font-semibold text-[var(--text-primary)] leading-tight line-clamp-1">{src.source}</span>
            <ExternalLink className="w-3 h-3 text-[var(--text-muted)] flex-shrink-0 opacity-0 group-hover:opacity-100 transition-opacity" />
          </div>
          <p className="text-[11px] text-[var(--text-muted)] line-clamp-2 mb-2">{src.preview}</p>
          <div className="flex items-center gap-2">
            {src.page && (
              <Badge variant="outline">p.{src.page}</Badge>
            )}
            <div className="flex items-center gap-1 ml-auto">
              <div className="flex gap-0.5">
                {[1, 2, 3, 4, 5].map((s) => (
                  <Star
                    key={s}
                    className={cn("w-2.5 h-2.5", s <= Math.round(src.score * 5) ? "text-amber-400 fill-amber-400" : "text-[var(--bg-tertiary)]")}
                  />
                ))}
              </div>
              <span className="text-[10px] text-[var(--text-muted)]">{(src.score * 100).toFixed(0)}%</span>
            </div>
          </div>
        </motion.div>
      ))}
    </div>
  );
}

function RetrievalTab({ sources }: { sources: SourceReference[] }) {
  const avgScore = sources.length ? sources.reduce((a, s) => a + s.score, 0) / sources.length : 0;

  return (
    <div className="space-y-3">
      <div className="p-3 rounded-xl bg-[var(--bg-secondary)] border border-[var(--border)]">
        <div className="text-[11px] font-semibold text-[var(--text-muted)] mb-2 uppercase tracking-wide">Retrieval Stats</div>
        <div className="space-y-2">
          <div className="flex justify-between text-[12px]">
            <span className="text-[var(--text-secondary)]">Chunks retrieved</span>
            <span className="font-semibold text-[var(--text-primary)]">{sources.length}</span>
          </div>
          <div className="flex justify-between text-[12px]">
            <span className="text-[var(--text-secondary)]">Avg relevance</span>
            <span className="font-semibold text-emerald-500">{(avgScore * 100).toFixed(1)}%</span>
          </div>
        </div>
      </div>

      <div className="p-3 rounded-xl bg-[var(--bg-secondary)] border border-[var(--border)]">
        <div className="text-[11px] font-semibold text-[var(--text-muted)] mb-2 uppercase tracking-wide">RAG Pipeline</div>
        <div className="space-y-1.5">
          {["Query Expansion", "Hybrid Search", "Re-ranking", "Context Assembly", "LLM Generation"].map((step, i) => (
            <div key={step} className="flex items-center gap-2 text-[11px]">
              <div className={cn("w-1.5 h-1.5 rounded-full flex-shrink-0",
                sources.length > 0 ? "bg-emerald-500" : "bg-[var(--bg-tertiary)]")} />
              <span className="text-[var(--text-secondary)]">{step}</span>
              {sources.length > 0 && (
                <span className="ml-auto text-emerald-500 font-medium">✓</span>
              )}
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}

function AgentsTab() {
  return (
    <div className="space-y-2">
      {mockAgents.map((agent, i) => (
        <div key={agent.name} className="p-3 rounded-xl bg-[var(--bg-secondary)] border border-[var(--border)]">
          <div className="flex items-center gap-2 mb-1.5">
            <div className={cn("status-dot", agent.status === "active" ? "online" : "idle")} />
            <span className="text-[12px] font-semibold text-[var(--text-primary)] flex-1">{agent.name}</span>
            <Badge variant={agent.status === "active" ? "success" : "default"}>{agent.status}</Badge>
          </div>
          <div className="flex items-center gap-3 text-[11px] text-[var(--text-muted)]">
            <span>Latency: <strong className="text-[var(--text-secondary)]">{agent.latency}</strong></span>
            <span>Calls: <strong className="text-[var(--text-secondary)]">{agent.calls}</strong></span>
          </div>
        </div>
      ))}
    </div>
  );
}

function MetricsTab({ stats, llmMode }: { stats: VectorStatsResponse | null; llmMode: string }) {
  return (
    <div className="space-y-2">
      <div className="p-3 rounded-xl bg-[var(--bg-secondary)] border border-[var(--border)]">
        <div className="text-[11px] font-semibold text-[var(--text-muted)] mb-2.5 uppercase tracking-wide">Vector Store</div>
        <div className="space-y-2">
          <div className="flex justify-between text-[12px]">
            <span className="text-[var(--text-secondary)]">Collection</span>
            <span className="font-medium text-[var(--text-primary)] truncate max-w-[100px]">{stats?.collection_name || "—"}</span>
          </div>
          <div className="flex justify-between text-[12px]">
            <span className="text-[var(--text-secondary)]">Total chunks</span>
            <span className="font-bold text-emerald-500">{stats?.total_chunks?.toLocaleString() || "0"}</span>
          </div>
          <div className="flex justify-between text-[12px]">
            <span className="text-[var(--text-secondary)]">LLM mode</span>
            <span className="font-medium text-blue-500 capitalize">{llmMode || "Local"}</span>
          </div>
        </div>
      </div>

      <div className="p-3 rounded-xl bg-[var(--bg-secondary)] border border-[var(--border)]">
        <div className="text-[11px] font-semibold text-[var(--text-muted)] mb-2.5 uppercase tracking-wide">Eval Scores</div>
        {[
          { label: "Faithfulness", value: 0.91, color: "bg-emerald-500" },
          { label: "Groundedness", value: 0.87, color: "bg-teal-500" },
          { label: "Relevance", value: 0.93, color: "bg-blue-500" },
          { label: "Precision", value: 0.84, color: "bg-violet-500" },
        ].map((m) => (
          <div key={m.label} className="mb-2">
            <div className="flex justify-between text-[11px] mb-1">
              <span className="text-[var(--text-secondary)]">{m.label}</span>
              <span className="font-semibold text-[var(--text-primary)]">{(m.value * 100).toFixed(0)}%</span>
            </div>
            <div className="h-1.5 rounded-full bg-[var(--bg-tertiary)]">
              <div className={cn("h-full rounded-full", m.color)} style={{ width: `${m.value * 100}%` }} />
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}
