import { motion } from "framer-motion";
import {
  Sun, Moon, Bell, ChevronDown, Search, Cpu, Database,
  CheckCircle2, AlertCircle, Zap, DollarSign
} from "lucide-react";
import type { ViewType } from "./Sidebar";

const viewLabels: Record<ViewType, { title: string; subtitle: string }> = {
  dashboard: { title: "Dashboard", subtitle: "Executive overview & platform metrics" },
  chat: { title: "AI Workspace", subtitle: "Grounded reasoning over enterprise knowledge" },
  sources: { title: "Knowledge Sources", subtitle: "Document ingestion & management" },
  collections: { title: "Collections", subtitle: "Organised knowledge collections" },
  agents: { title: "Agent Orchestration", subtitle: "Active RAG agents & execution timeline" },
  graph: { title: "Knowledge Graph", subtitle: "Entity relationships & document topology" },
  observability: { title: "Observability", subtitle: "Retrieval analytics & evaluation metrics" },
  settings: { title: "Settings", subtitle: "Platform configuration & preferences" },
};

interface HeaderProps {
  darkMode: boolean;
  onToggleDark: () => void;
  collectionName: string;
  documentCount: number;
  chunkCount: number;
  llmMode: string;
  activeView: ViewType;
}

export function Header({
  darkMode, onToggleDark, collectionName, documentCount, chunkCount, llmMode, activeView
}: HeaderProps) {
  const { title, subtitle } = viewLabels[activeView];
  const isHealthy = true;

  return (
    <header className="h-14 flex items-center px-5 border-b border-[var(--border)] bg-[var(--bg-surface)] flex-shrink-0 gap-4">
      {/* Page title */}
      <div className="flex-1 min-w-0">
        <div className="flex items-center gap-2">
          <h1 className="text-[15px] font-semibold text-[var(--text-primary)] truncate">{title}</h1>
        </div>
        <p className="text-[11px] text-[var(--text-muted)] truncate hidden sm:block">{subtitle}</p>
      </div>

      {/* Status pills */}
      <div className="hidden lg:flex items-center gap-2">
        {/* Collection */}
        <div className="flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-[var(--bg-secondary)] border border-[var(--border)]">
          <Database className="w-3 h-3 text-emerald-500" />
          <span className="text-[11px] font-medium text-[var(--text-secondary)] truncate max-w-[100px]">{collectionName}</span>
        </div>

        {/* Model */}
        <div className="flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-[var(--bg-secondary)] border border-[var(--border)]">
          <Cpu className="w-3 h-3 text-blue-500" />
          <span className="text-[11px] font-medium text-[var(--text-secondary)] capitalize">{llmMode || "Local"}</span>
        </div>

        {/* Docs indexed */}
        <div className="flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-[var(--bg-secondary)] border border-[var(--border)]">
          <span className="text-[11px] font-medium text-[var(--text-secondary)]">
            <span className="font-bold text-[var(--text-primary)]">{documentCount}</span> docs ·{" "}
            <span className="font-bold text-emerald-500">{chunkCount.toLocaleString()}</span> chunks
          </span>
        </div>

        {/* Health */}
        <div className="flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-[var(--bg-secondary)] border border-[var(--border)]">
          {isHealthy ? (
            <CheckCircle2 className="w-3 h-3 text-emerald-500" />
          ) : (
            <AlertCircle className="w-3 h-3 text-amber-500" />
          )}
          <span className={`text-[11px] font-medium ${isHealthy ? "text-emerald-600 dark:text-emerald-400" : "text-amber-600"}`}>
            {isHealthy ? "Healthy" : "Degraded"}
          </span>
        </div>
      </div>

      {/* Actions */}
      <div className="flex items-center gap-1.5">
        {/* Theme toggle */}
        <motion.button
          whileTap={{ scale: 0.92 }}
          onClick={onToggleDark}
          className="w-8 h-8 rounded-lg flex items-center justify-center text-[var(--text-muted)] hover:bg-[var(--bg-secondary)] hover:text-[var(--text-primary)] transition-colors"
          title="Toggle theme"
        >
          {darkMode
            ? <Sun className="w-4 h-4" />
            : <Moon className="w-4 h-4" />}
        </motion.button>

        {/* Notification bell */}
        <button className="w-8 h-8 rounded-lg flex items-center justify-center text-[var(--text-muted)] hover:bg-[var(--bg-secondary)] hover:text-[var(--text-primary)] transition-colors relative">
          <Bell className="w-4 h-4" />
          <span className="absolute top-1.5 right-1.5 w-1.5 h-1.5 rounded-full bg-emerald-500" />
        </button>

        {/* User avatar */}
        <button className="flex items-center gap-2 pl-1 pr-2 py-1 rounded-lg hover:bg-[var(--bg-secondary)] transition-colors">
          <div className="w-7 h-7 rounded-full bg-gradient-to-br from-emerald-400 to-teal-500 flex items-center justify-center text-white text-[11px] font-bold flex-shrink-0">
            U
          </div>
          <div className="hidden sm:block text-left">
            <div className="text-[12px] font-medium text-[var(--text-primary)] leading-tight">User</div>
            <div className="text-[10px] text-[var(--text-muted)] leading-tight">Admin</div>
          </div>
          <ChevronDown className="w-3 h-3 text-[var(--text-muted)] hidden sm:block" />
        </button>
      </div>
    </header>
  );
}
