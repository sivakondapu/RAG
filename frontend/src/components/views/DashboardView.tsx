import { motion } from "framer-motion";
import {
  FileText, Database, Bot, MessageSquare, Zap, TrendingUp,
  UploadCloud, ArrowRight, Shield, Network, Activity, Clock,
  BarChart2, CheckCircle2, AlertTriangle, Search
} from "lucide-react";
import { Button } from "../ui/button";
import { Badge } from "../ui/badge";
import type { DocumentFileSummary, VectorStatsResponse } from "../../types/api";
import type { ViewType } from "../layout/Sidebar";
import { cn } from "../../lib/utils";

interface DashboardViewProps {
  documents: DocumentFileSummary[];
  stats: VectorStatsResponse | null;
  onNavigate: (v: ViewType) => void;
  onUpload: (files: File[], options?: { department?: string; allowedGroups?: string }) => void;
  isUploading: boolean;
}

const container = {
  hidden: { opacity: 0 },
  show: { opacity: 1, transition: { staggerChildren: 0.06 } },
};
const item = { hidden: { opacity: 0, y: 12 }, show: { opacity: 1, y: 0 } };

const ragCapabilities = [
  { label: "Naive RAG", color: "text-emerald-500", bg: "bg-emerald-50 dark:bg-emerald-900/20" },
  { label: "Advanced RAG", color: "text-teal-500", bg: "bg-teal-50 dark:bg-teal-900/20" },
  { label: "Hybrid Search", color: "text-blue-500", bg: "bg-blue-50 dark:bg-blue-900/20" },
  { label: "Agentic RAG", color: "text-indigo-500", bg: "bg-indigo-50 dark:bg-indigo-900/20" },
  { label: "Graph RAG", color: "text-violet-500", bg: "bg-violet-50 dark:bg-violet-900/20" },
  { label: "Multimodal RAG", color: "text-pink-500", bg: "bg-pink-50 dark:bg-pink-900/20" },
  { label: "Self-RAG", color: "text-amber-500", bg: "bg-amber-50 dark:bg-amber-900/20" },
  { label: "Corrective RAG", color: "text-orange-500", bg: "bg-orange-50 dark:bg-orange-900/20" },
  { label: "Adaptive RAG", color: "text-cyan-500", bg: "bg-cyan-50 dark:bg-cyan-900/20" },
  { label: "Multi-Hop RAG", color: "text-rose-500", bg: "bg-rose-50 dark:bg-rose-900/20" },
  { label: "Federated RAG", color: "text-lime-600", bg: "bg-lime-50 dark:bg-lime-900/20" },
];

const quickActions = [
  { id: "chat" as ViewType, icon: MessageSquare, title: "Ask AI", subtitle: "Query your knowledge base", color: "from-emerald-500 to-teal-500", glow: "rgba(16,185,129,0.25)" },
  { id: "sources" as ViewType, icon: UploadCloud, title: "Ingest Docs", subtitle: "Upload & index documents", color: "from-blue-500 to-indigo-500", glow: "rgba(59,130,246,0.25)" },
  { id: "agents" as ViewType, icon: Bot, title: "Agents", subtitle: "Manage RAG agents", color: "from-violet-500 to-purple-500", glow: "rgba(139,92,246,0.25)" },
  { id: "graph" as ViewType, icon: Network, title: "Knowledge Graph", subtitle: "Explore relationships", color: "from-amber-500 to-orange-500", glow: "rgba(245,158,11,0.25)" },
];

const examplePrompts = [
  "What is our P1 SLA acknowledgement policy?",
  "Summarise the Q4 financial results",
  "What are the security compliance requirements?",
  "Compare vacation policies across departments",
  "List all active procurement contracts",
];

const departments = [
  { name: "HR", icon: "👥", docs: 0, color: "bg-blue-50 dark:bg-blue-900/20 text-blue-600 dark:text-blue-400" },
  { name: "Finance", icon: "💰", docs: 0, color: "bg-emerald-50 dark:bg-emerald-900/20 text-emerald-600 dark:text-emerald-400" },
  { name: "Legal", icon: "⚖️", docs: 0, color: "bg-violet-50 dark:bg-violet-900/20 text-violet-600 dark:text-violet-400" },
  { name: "IT", icon: "💻", docs: 0, color: "bg-cyan-50 dark:bg-cyan-900/20 text-cyan-600 dark:text-cyan-400" },
  { name: "Compliance", icon: "🛡️", docs: 0, color: "bg-amber-50 dark:bg-amber-900/20 text-amber-600 dark:text-amber-400" },
  { name: "Procurement", icon: "📦", docs: 0, color: "bg-rose-50 dark:bg-rose-900/20 text-rose-600 dark:text-rose-400" },
];

export function DashboardView({ documents, stats, onNavigate, isUploading }: DashboardViewProps) {
  const hasData = documents.length > 0;
  const chunkCount = stats?.total_chunks ?? 0;

  return (
    <div className="flex-1 overflow-y-auto custom-scroll bg-mesh">
      {!hasData ? (
        <EmptyState onNavigate={onNavigate} />
      ) : (
        <PopulatedDashboard documents={documents} stats={stats} onNavigate={onNavigate} chunkCount={chunkCount} />
      )}
    </div>
  );
}

function EmptyState({ onNavigate }: { onNavigate: (v: ViewType) => void }) {
  return (
    <div className="max-w-5xl mx-auto px-8 py-10">
      {/* Hero */}
      <motion.div
        initial={{ opacity: 0, y: 20 }}
        animate={{ opacity: 1, y: 0 }}
        className="text-center mb-12"
      >
        <div className="inline-flex items-center gap-2 px-3 py-1.5 rounded-full bg-emerald-50 dark:bg-emerald-900/20 border border-emerald-200 dark:border-emerald-800/50 text-emerald-700 dark:text-emerald-400 text-[12px] font-medium mb-6">
          <Zap className="w-3.5 h-3.5" />
          Enterprise AI Knowledge Platform
        </div>
        <h1 className="text-4xl font-bold text-[var(--text-primary)] mb-4 leading-tight">
          Enterprise{" "}
          <span className="gradient-text">Knowledge Intelligence</span>
        </h1>
        <p className="text-lg text-[var(--text-secondary)] max-w-2xl mx-auto leading-relaxed">
          Grounded AI answers from enterprise documents, policies, procedures
          and knowledge graphs — across HR, Finance, Legal, IT and beyond.
        </p>

        {/* RAG capabilities */}
        <div className="flex flex-wrap justify-center gap-2 mt-6">
          {ragCapabilities.map((cap) => (
            <span
              key={cap.label}
              className={cn("px-2.5 py-1 rounded-full text-[11px] font-medium border border-current/20", cap.color, cap.bg)}
            >
              {cap.label}
            </span>
          ))}
        </div>
      </motion.div>

      {/* Quick actions */}
      <motion.div
        variants={container} initial="hidden" animate="show"
        className="grid grid-cols-2 lg:grid-cols-4 gap-4 mb-10"
      >
        {quickActions.map((action) => {
          const Icon = action.icon;
          return (
            <motion.button
              key={action.id}
              variants={item}
              onClick={() => onNavigate(action.id)}
              className="group p-5 rounded-2xl bg-[var(--bg-surface)] border border-[var(--border)] text-left hover:border-transparent transition-all duration-200 hover:-translate-y-1"
              style={{ "--glow": action.glow } as React.CSSProperties}
              whileHover={{ boxShadow: `0 8px 30px ${action.glow}` }}
              whileTap={{ scale: 0.97 }}
            >
              <div className={cn("w-10 h-10 rounded-xl bg-gradient-to-br flex items-center justify-center mb-3 shadow-lg", action.color)}>
                <Icon className="w-5 h-5 text-white" strokeWidth={1.8} />
              </div>
              <div className="font-semibold text-[14px] text-[var(--text-primary)] mb-0.5">{action.title}</div>
              <div className="text-[12px] text-[var(--text-muted)]">{action.subtitle}</div>
            </motion.button>
          );
        })}
      </motion.div>

      {/* Upload CTA */}
      <motion.div
        initial={{ opacity: 0, y: 12 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ delay: 0.3 }}
        className="mb-10"
      >
        <motion.button
          onClick={() => onNavigate("sources")}
          className="w-full p-8 rounded-2xl border-2 border-dashed border-emerald-300 dark:border-emerald-800/60 bg-emerald-50/50 dark:bg-emerald-900/10 hover:bg-emerald-50 dark:hover:bg-emerald-900/15 hover:border-emerald-400 transition-all duration-200 group text-center"
          whileHover={{ scale: 1.005 }}
          whileTap={{ scale: 0.998 }}
        >
          <div className="w-14 h-14 rounded-2xl bg-gradient-to-br from-emerald-500 to-teal-500 flex items-center justify-center mx-auto mb-4 shadow-[0_8px_20px_rgba(16,185,129,0.3)] group-hover:scale-110 transition-transform">
            <UploadCloud className="w-7 h-7 text-white" strokeWidth={1.8} />
          </div>
          <div className="text-[16px] font-semibold text-emerald-700 dark:text-emerald-400 mb-1">
            Upload your first document
          </div>
          <div className="text-[13px] text-[var(--text-muted)]">
            PDF, Word, Excel, CSV, Images, Markdown, JSON — multimodal OCR included
          </div>
          <div className="mt-4 inline-flex items-center gap-1.5 text-[12px] text-emerald-600 dark:text-emerald-400 font-medium">
            Open Knowledge Ingestion Center <ArrowRight className="w-3.5 h-3.5" />
          </div>
        </motion.button>
      </motion.div>

      {/* Example prompts */}
      <motion.div initial={{ opacity: 0 }} animate={{ opacity: 1 }} transition={{ delay: 0.4 }}>
        <div className="flex items-center gap-2 mb-4">
          <Search className="w-4 h-4 text-[var(--text-muted)]" />
          <span className="text-[13px] font-semibold text-[var(--text-secondary)]">Example prompts</span>
        </div>
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
          {examplePrompts.map((prompt) => (
            <button
              key={prompt}
              onClick={() => onNavigate("chat")}
              className="text-left px-4 py-2.5 rounded-xl bg-[var(--bg-surface)] border border-[var(--border)] text-[13px] text-[var(--text-secondary)] hover:border-emerald-300 dark:hover:border-emerald-700 hover:text-[var(--text-primary)] transition-colors group flex items-center justify-between gap-2"
            >
              <span className="truncate">{prompt}</span>
              <ArrowRight className="w-3.5 h-3.5 flex-shrink-0 opacity-0 group-hover:opacity-100 transition-opacity text-emerald-500" />
            </button>
          ))}
        </div>
      </motion.div>
    </div>
  );
}

function PopulatedDashboard({
  documents, stats, onNavigate, chunkCount
}: {
  documents: DocumentFileSummary[];
  stats: VectorStatsResponse | null;
  onNavigate: (v: ViewType) => void;
  chunkCount: number;
}) {
  const indexed = documents.filter(d => d.status === "indexed").length;
  const failed = documents.filter(d => d.status === "failed").length;

  const metricCards = [
    { label: "Documents", value: documents.length, icon: FileText, color: "green", delta: "+3 today" },
    { label: "Vector Chunks", value: chunkCount.toLocaleString(), icon: Database, color: "blue", delta: "Indexed" },
    { label: "Active Agents", value: "5", icon: Bot, color: "purple", delta: "3 online" },
    { label: "Queries Today", value: "—", icon: MessageSquare, color: "amber", delta: "Tracked" },
    { label: "Avg Latency", value: "—ms", icon: Clock, color: "green", delta: "p95" },
    { label: "Success Rate", value: "—%", icon: TrendingUp, color: "green", delta: "7d avg" },
  ];

  return (
    <div className="max-w-6xl mx-auto px-6 py-6">
      {/* Welcome */}
      <div className="mb-6">
        <h2 className="text-[20px] font-bold text-[var(--text-primary)]">Good morning 👋</h2>
        <p className="text-[13px] text-[var(--text-muted)] mt-0.5">
          Your knowledge platform is healthy. {indexed} documents indexed, {chunkCount.toLocaleString()} chunks ready.
        </p>
      </div>

      {/* Metric cards */}
      <motion.div
        variants={container} initial="hidden" animate="show"
        className="grid grid-cols-2 lg:grid-cols-3 xl:grid-cols-6 gap-3 mb-6"
      >
        {metricCards.map((card) => {
          const Icon = card.icon;
          return (
            <motion.div key={card.label} variants={item} className={cn("metric-card", card.color)}>
              <div className="flex items-center justify-between mb-1">
                <span className="text-[11px] font-medium text-[var(--text-muted)] uppercase tracking-wide">{card.label}</span>
                <Icon className="w-3.5 h-3.5 text-[var(--text-muted)]" />
              </div>
              <div className="text-2xl font-bold text-[var(--text-primary)]">{card.value}</div>
              <div className="text-[10px] text-[var(--text-muted)]">{card.delta}</div>
            </motion.div>
          );
        })}
      </motion.div>

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-4 mb-4">
        {/* Quick actions */}
        <motion.div
          variants={container} initial="hidden" animate="show"
          className="grid grid-cols-2 gap-3 lg:col-span-2"
        >
          {quickActions.map((action) => {
            const Icon = action.icon;
            return (
              <motion.button
                key={action.id}
                variants={item}
                onClick={() => onNavigate(action.id)}
                className="p-4 rounded-xl bg-[var(--bg-surface)] border border-[var(--border)] text-left hover:border-transparent transition-all duration-200"
                whileHover={{ boxShadow: `0 6px 24px ${action.glow}`, y: -2 }}
                whileTap={{ scale: 0.97 }}
              >
                <div className={cn("w-8 h-8 rounded-lg bg-gradient-to-br flex items-center justify-center mb-2", action.color)}>
                  <Icon className="w-4 h-4 text-white" strokeWidth={1.8} />
                </div>
                <div className="font-semibold text-[13px] text-[var(--text-primary)]">{action.title}</div>
                <div className="text-[11px] text-[var(--text-muted)]">{action.subtitle}</div>
              </motion.button>
            );
          })}
        </motion.div>

        {/* Department coverage */}
        <motion.div
          initial={{ opacity: 0, x: 12 }}
          animate={{ opacity: 1, x: 0 }}
          transition={{ delay: 0.2 }}
          className="ent-card p-4"
        >
          <div className="flex items-center justify-between mb-3">
            <span className="text-[12px] font-semibold text-[var(--text-primary)]">Dept. Coverage</span>
            <Shield className="w-3.5 h-3.5 text-[var(--text-muted)]" />
          </div>
          <div className="space-y-1.5">
            {departments.map((dept) => (
              <div key={dept.name} className="flex items-center gap-2">
                <span className={cn("w-6 h-6 rounded-md text-[12px] flex items-center justify-center", dept.color)}>
                  {dept.icon}
                </span>
                <span className="text-[12px] text-[var(--text-secondary)] flex-1">{dept.name}</span>
                <Badge variant={dept.docs > 0 ? "success" : "default"}>{dept.docs} docs</Badge>
              </div>
            ))}
          </div>
        </motion.div>
      </div>

      {/* Recent documents */}
      {documents.length > 0 && (
        <motion.div initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} transition={{ delay: 0.3 }} className="ent-card">
          <div className="flex items-center justify-between px-4 py-3 border-b border-[var(--border)]">
            <span className="text-[13px] font-semibold text-[var(--text-primary)]">Recent Documents</span>
            <button onClick={() => onNavigate("sources")} className="text-[12px] text-emerald-500 hover:text-emerald-600 font-medium flex items-center gap-1">
              View all <ArrowRight className="w-3 h-3" />
            </button>
          </div>
          <div className="divide-y divide-[var(--border)]">
            {documents.slice(0, 5).map((doc) => (
              <div key={doc.document_id} className="flex items-center gap-3 px-4 py-3">
                <div className="w-8 h-8 rounded-lg bg-[var(--bg-secondary)] flex items-center justify-center flex-shrink-0">
                  <FileText className="w-4 h-4 text-[var(--text-muted)]" />
                </div>
                <div className="flex-1 min-w-0">
                  <div className="text-[13px] font-medium text-[var(--text-primary)] truncate">{doc.file_name}</div>
                  <div className="text-[11px] text-[var(--text-muted)]">{doc.chunked_documents} chunks</div>
                </div>
                <Badge variant={doc.status === "indexed" ? "success" : doc.status === "failed" ? "danger" : "default"} dot>
                  {doc.status}
                </Badge>
              </div>
            ))}
          </div>
        </motion.div>
      )}
    </div>
  );
}
