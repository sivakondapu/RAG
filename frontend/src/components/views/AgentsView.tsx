import { useState } from "react";
import { motion } from "framer-motion";
import {
  Bot, Network, Search, BarChart2, GitBranch, Shield,
  CheckCircle2, Clock, Zap, Play, Pause, RefreshCw,
  ChevronRight, Activity, ArrowRight
} from "lucide-react";
import { Badge } from "../ui/badge";
import { cn } from "../../lib/utils";

const agents = [
  {
    id: "router",
    name: "Router Agent",
    description: "Analyses query intent and routes to specialist agents",
    icon: GitBranch,
    color: "from-emerald-500 to-teal-500",
    glow: "rgba(16,185,129,0.25)",
    status: "active",
    calls: 248,
    latency: "12ms",
    successRate: 99.2,
    capability: "Intent Classification · Query Decomposition",
    lastRun: "2s ago",
  },
  {
    id: "hr",
    name: "HR Agent",
    description: "Handles HR policy, leave, payroll and compliance queries",
    icon: Shield,
    color: "from-blue-500 to-indigo-500",
    glow: "rgba(59,130,246,0.25)",
    status: "active",
    calls: 92,
    latency: "84ms",
    successRate: 97.8,
    capability: "Naive RAG · Hybrid Search",
    lastRun: "15s ago",
  },
  {
    id: "retrieval",
    name: "Retrieval Agent",
    description: "Dense + sparse hybrid retrieval with re-ranking",
    icon: Search,
    color: "from-violet-500 to-purple-500",
    glow: "rgba(139,92,246,0.25)",
    status: "active",
    calls: 312,
    latency: "210ms",
    successRate: 98.6,
    capability: "Advanced RAG · BM25 + Dense · Cross-Encoder",
    lastRun: "just now",
  },
  {
    id: "graph",
    name: "Knowledge Graph Agent",
    description: "Traverses entity relationships and multi-hop reasoning",
    icon: Network,
    color: "from-amber-500 to-orange-500",
    glow: "rgba(245,158,11,0.25)",
    status: "idle",
    calls: 28,
    latency: "340ms",
    successRate: 95.1,
    capability: "Graph RAG · Multi-Hop RAG",
    lastRun: "5m ago",
  },
  {
    id: "evaluation",
    name: "Evaluation Agent",
    description: "Scores faithfulness, groundedness and hallucination",
    icon: BarChart2,
    color: "from-rose-500 to-pink-500",
    glow: "rgba(244,63,94,0.25)",
    status: "idle",
    calls: 55,
    latency: "180ms",
    successRate: 100,
    capability: "Self-RAG · Corrective RAG · RAGAS Eval",
    lastRun: "8m ago",
  },
];

const timeline = [
  { time: "14:22:01", agent: "Router Agent", event: "Query received — routed to HR Agent", status: "success" },
  { time: "14:22:01", agent: "Retrieval Agent", event: "Hybrid search: 6 chunks retrieved (avg 0.88 score)", status: "success" },
  { time: "14:22:02", agent: "HR Agent", event: "Context assembled, LLM generation started", status: "success" },
  { time: "14:22:03", agent: "Evaluation Agent", event: "Faithfulness: 0.94 · Groundedness: 0.91", status: "success" },
  { time: "14:22:03", agent: "Router Agent", event: "Response delivered to user", status: "success" },
];

const ragTypes = [
  { type: "Naive RAG", agent: "HR Agent", desc: "Direct retrieval → generation", color: "text-emerald-500", bg: "bg-emerald-50 dark:bg-emerald-900/20" },
  { type: "Advanced RAG", agent: "Retrieval Agent", desc: "Query expansion + re-ranking", color: "text-blue-500", bg: "bg-blue-50 dark:bg-blue-900/20" },
  { type: "Hybrid Search", agent: "Retrieval Agent", desc: "BM25 + Dense vectors fused", color: "text-violet-500", bg: "bg-violet-50 dark:bg-violet-900/20" },
  { type: "Graph RAG", agent: "Graph Agent", desc: "Entity relationship traversal", color: "text-amber-500", bg: "bg-amber-50 dark:bg-amber-900/20" },
  { type: "Self-RAG", agent: "Eval Agent", desc: "Reflection + self-critique", color: "text-rose-500", bg: "bg-rose-50 dark:bg-rose-900/20" },
  { type: "Multi-Hop RAG", agent: "Graph Agent", desc: "Multi-step reasoning chains", color: "text-cyan-500", bg: "bg-cyan-50 dark:bg-cyan-900/20" },
];

export function AgentsView() {
  const [expanded, setExpanded] = useState<string | null>(null);
  const activeCount = agents.filter(a => a.status === "active").length;

  return (
    <div className="flex-1 overflow-y-auto custom-scroll">
      <div className="max-w-5xl mx-auto px-6 py-6 space-y-5">
        {/* Header */}
        <div className="flex items-center justify-between">
          <div>
            <h2 className="text-[18px] font-bold text-[var(--text-primary)]">Agent Orchestration</h2>
            <p className="text-[13px] text-[var(--text-muted)] mt-0.5">
              {activeCount} agents active · Agentic RAG pipeline
            </p>
          </div>
          <div className="flex items-center gap-2">
            <Badge variant="success" dot>{activeCount} active</Badge>
            <button className="w-8 h-8 rounded-lg flex items-center justify-center bg-[var(--bg-secondary)] border border-[var(--border)] text-[var(--text-muted)] hover:text-[var(--text-primary)] transition-colors">
              <RefreshCw className="w-3.5 h-3.5" />
            </button>
          </div>
        </div>

        {/* Agent cards */}
        <div className="space-y-3">
          {agents.map((agent, i) => {
            const Icon = agent.icon;
            const isExpanded = expanded === agent.id;
            return (
              <motion.div
                key={agent.id}
                initial={{ opacity: 0, y: 8 }}
                animate={{ opacity: 1, y: 0 }}
                transition={{ delay: i * 0.06 }}
                className="ent-card overflow-hidden"
              >
                <div
                  className="flex items-center gap-4 px-4 py-4 cursor-pointer hover:bg-[var(--bg-secondary)]/40 transition-colors"
                  onClick={() => setExpanded(isExpanded ? null : agent.id)}
                >
                  {/* Icon */}
                  <div className={cn("w-10 h-10 rounded-xl bg-gradient-to-br flex items-center justify-center flex-shrink-0 shadow-md", agent.color)}>
                    <Icon className="w-5 h-5 text-white" strokeWidth={1.8} />
                  </div>

                  {/* Info */}
                  <div className="flex-1 min-w-0">
                    <div className="flex items-center gap-2 mb-0.5">
                      <span className="text-[14px] font-semibold text-[var(--text-primary)]">{agent.name}</span>
                      <Badge variant={agent.status === "active" ? "success" : "default"} dot>{agent.status}</Badge>
                    </div>
                    <p className="text-[12px] text-[var(--text-muted)] truncate">{agent.description}</p>
                    <div className="flex flex-wrap gap-1.5 mt-1">
                      {agent.capability.split(" · ").map((cap) => (
                        <span key={cap} className="text-[10px] px-1.5 py-0.5 rounded-md bg-[var(--bg-secondary)] border border-[var(--border)] text-[var(--text-muted)]">
                          {cap}
                        </span>
                      ))}
                    </div>
                  </div>

                  {/* Stats */}
                  <div className="hidden sm:flex items-center gap-5 text-right flex-shrink-0">
                    <div>
                      <div className="text-[15px] font-bold text-[var(--text-primary)]">{agent.calls}</div>
                      <div className="text-[10px] text-[var(--text-muted)]">Calls</div>
                    </div>
                    <div>
                      <div className="text-[15px] font-bold text-emerald-500">{agent.latency}</div>
                      <div className="text-[10px] text-[var(--text-muted)]">Latency</div>
                    </div>
                    <div>
                      <div className="text-[15px] font-bold text-blue-500">{agent.successRate}%</div>
                      <div className="text-[10px] text-[var(--text-muted)]">Success</div>
                    </div>
                  </div>

                  <ChevronRight className={cn("w-4 h-4 text-[var(--text-muted)] transition-transform flex-shrink-0", isExpanded && "rotate-90")} />
                </div>

                {/* Expanded detail */}
                {isExpanded && (
                  <motion.div
                    initial={{ height: 0, opacity: 0 }}
                    animate={{ height: "auto", opacity: 1 }}
                    exit={{ height: 0, opacity: 0 }}
                    className="border-t border-[var(--border)] px-4 py-3 bg-[var(--bg-secondary)]/40"
                  >
                    <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 text-center">
                      <div className="ent-card p-3">
                        <div className="text-[14px] font-bold text-[var(--text-primary)]">{agent.calls}</div>
                        <div className="text-[10px] text-[var(--text-muted)]">Total Calls</div>
                      </div>
                      <div className="ent-card p-3">
                        <div className="text-[14px] font-bold text-emerald-500">{agent.latency}</div>
                        <div className="text-[10px] text-[var(--text-muted)]">Avg Latency</div>
                      </div>
                      <div className="ent-card p-3">
                        <div className="text-[14px] font-bold text-blue-500">{agent.successRate}%</div>
                        <div className="text-[10px] text-[var(--text-muted)]">Success Rate</div>
                      </div>
                      <div className="ent-card p-3">
                        <div className="text-[14px] font-bold text-[var(--text-primary)]">{agent.lastRun}</div>
                        <div className="text-[10px] text-[var(--text-muted)]">Last Run</div>
                      </div>
                    </div>
                  </motion.div>
                )}
              </motion.div>
            );
          })}
        </div>

        {/* Execution timeline */}
        <div className="ent-card">
          <div className="flex items-center gap-2 px-4 py-3 border-b border-[var(--border)]">
            <Activity className="w-4 h-4 text-emerald-500" />
            <span className="text-[13px] font-semibold text-[var(--text-primary)]">Execution Timeline</span>
            <Badge variant="success" className="ml-auto">Latest trace</Badge>
          </div>
          <div className="divide-y divide-[var(--border)]">
            {timeline.map((entry, i) => (
              <motion.div
                key={i}
                initial={{ opacity: 0, x: -8 }}
                animate={{ opacity: 1, x: 0 }}
                transition={{ delay: i * 0.08 }}
                className="flex items-center gap-3 px-4 py-2.5"
              >
                <span className="text-[11px] font-mono text-[var(--text-muted)] w-16 flex-shrink-0">{entry.time}</span>
                <div className="w-1.5 h-1.5 rounded-full bg-emerald-500 flex-shrink-0" />
                <div className="flex-1 min-w-0">
                  <span className="text-[11px] font-semibold text-emerald-600 dark:text-emerald-400 mr-2">{entry.agent}</span>
                  <span className="text-[12px] text-[var(--text-secondary)]">{entry.event}</span>
                </div>
                <CheckCircle2 className="w-3.5 h-3.5 text-emerald-500 flex-shrink-0" />
              </motion.div>
            ))}
          </div>
        </div>

        {/* RAG type grid */}
        <div>
          <div className="text-[13px] font-semibold text-[var(--text-primary)] mb-3">Supported RAG Architectures</div>
          <div className="grid grid-cols-2 sm:grid-cols-3 gap-2">
            {ragTypes.map((r) => (
              <div key={r.type} className="p-3 rounded-xl bg-[var(--bg-surface)] border border-[var(--border)]">
                <div className={cn("text-[12px] font-bold mb-0.5", r.color, r.bg.replace("bg-", "text-").split(" ")[0])}>{r.type}</div>
                <div className="text-[11px] text-[var(--text-muted)] mb-1">{r.desc}</div>
                <div className="text-[10px] text-[var(--text-muted)] font-medium">{r.agent}</div>
              </div>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}
