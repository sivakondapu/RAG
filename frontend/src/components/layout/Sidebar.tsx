import { motion, AnimatePresence } from "framer-motion";
import {
  LayoutDashboard, MessageSquare, Database, FolderOpen, Bot,
  Network, BarChart3, Activity, Settings, ChevronLeft, ChevronRight,
  Zap, Shield, FileText, Search
} from "lucide-react";
import { cn } from "../../lib/utils";

export type ViewType =
  | "dashboard" | "chat" | "sources" | "collections"
  | "agents" | "graph" | "observability" | "settings";

interface NavItem {
  id: ViewType;
  label: string;
  icon: React.ElementType;
  badge?: string | number;
  badgeColor?: string;
  description?: string;
}

const navSections: { title: string; items: NavItem[] }[] = [
  {
    title: "Workspace",
    items: [
      { id: "dashboard", label: "Dashboard", icon: LayoutDashboard, description: "Overview & metrics" },
      { id: "chat", label: "AI Workspace", icon: MessageSquare, description: "Chat with your knowledge" },
    ],
  },
  {
    title: "Knowledge",
    items: [
      { id: "sources", label: "Knowledge Sources", icon: Database, description: "Documents & files" },
      { id: "collections", label: "Collections", icon: FolderOpen, description: "Organised groups" },
      { id: "graph", label: "Knowledge Graph", icon: Network, description: "Entity relationships" },
    ],
  },
  {
    title: "Intelligence",
    items: [
      { id: "agents", label: "Agents", icon: Bot, badge: "5", badgeColor: "emerald", description: "Active RAG agents" },
      { id: "observability", label: "Observability", icon: Activity, description: "Retrieval analytics" },
    ],
  },
  {
    title: "System",
    items: [
      { id: "settings", label: "Settings", icon: Settings, description: "Configuration" },
    ],
  },
];

interface SidebarProps {
  activeView: ViewType;
  onNavigate: (v: ViewType) => void;
  collapsed: boolean;
  onToggleCollapse: () => void;
  documentCount: number;
  chunkCount: number;
}

export function Sidebar({ activeView, onNavigate, collapsed, onToggleCollapse, documentCount, chunkCount }: SidebarProps) {
  return (
    <motion.aside
      animate={{ width: collapsed ? 56 : 220 }}
      transition={{ duration: 0.22, ease: [0.4, 0, 0.2, 1] }}
      className="relative flex flex-col h-full bg-[var(--bg-surface)] border-r border-[var(--border)] overflow-hidden flex-shrink-0 z-10"
    >
      {/* Logo */}
      <div className="flex items-center h-14 px-3 border-b border-[var(--border)] flex-shrink-0">
        <div className="flex items-center gap-2.5 min-w-0">
          <div className="w-8 h-8 rounded-xl bg-gradient-to-br from-emerald-500 to-teal-500 flex items-center justify-center flex-shrink-0 shadow-[0_4px_12px_rgba(16,185,129,0.35)]">
            <Zap className="w-4 h-4 text-white" strokeWidth={2.5} />
          </div>
          <AnimatePresence>
            {!collapsed && (
              <motion.div
                initial={{ opacity: 0, x: -6 }}
                animate={{ opacity: 1, x: 0 }}
                exit={{ opacity: 0, x: -6 }}
                transition={{ duration: 0.15 }}
                className="min-w-0"
              >
                <div className="text-[13px] font-bold text-[var(--text-primary)] leading-tight truncate">
                  KnowledgeAI
                </div>
                <div className="text-[10px] text-[var(--text-muted)] font-medium truncate">Enterprise Platform</div>
              </motion.div>
            )}
          </AnimatePresence>
        </div>
      </div>

      {/* Nav */}
      <nav className="flex-1 overflow-y-auto overflow-x-hidden py-2 custom-scroll px-2">
        {navSections.map((section) => (
          <div key={section.title} className="mb-1">
            <AnimatePresence>
              {!collapsed && (
                <motion.div
                  initial={{ opacity: 0 }}
                  animate={{ opacity: 1 }}
                  exit={{ opacity: 0 }}
                  className="px-2 py-1.5 text-[10px] font-semibold uppercase tracking-widest text-[var(--text-muted)]"
                >
                  {section.title}
                </motion.div>
              )}
            </AnimatePresence>
            {section.items.map((item) => {
              const Icon = item.icon;
              const isActive = activeView === item.id;
              return (
                <button
                  key={item.id}
                  onClick={() => onNavigate(item.id)}
                  title={collapsed ? item.label : undefined}
                  className={cn(
                    "nav-item w-full text-left",
                    isActive && "active",
                    collapsed && "justify-center px-0"
                  )}
                >
                  <Icon
                    className={cn(
                      "flex-shrink-0 transition-colors",
                      collapsed ? "w-5 h-5" : "w-4 h-4",
                      isActive
                        ? "text-emerald-500 dark:text-emerald-400"
                        : "text-[var(--text-muted)]"
                    )}
                    strokeWidth={isActive ? 2.2 : 1.8}
                  />
                  <AnimatePresence>
                    {!collapsed && (
                      <motion.span
                        initial={{ opacity: 0 }}
                        animate={{ opacity: 1 }}
                        exit={{ opacity: 0 }}
                        className="flex-1 truncate text-left"
                      >
                        {item.label}
                      </motion.span>
                    )}
                  </AnimatePresence>
                  {!collapsed && item.badge && (
                    <span className="ml-auto text-[10px] font-bold px-1.5 py-0.5 rounded-full bg-emerald-100 text-emerald-700 dark:bg-emerald-900/30 dark:text-emerald-400">
                      {item.badge}
                    </span>
                  )}
                </button>
              );
            })}
          </div>
        ))}
      </nav>

      {/* Stats */}
      <AnimatePresence>
        {!collapsed && (
          <motion.div
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            className="mx-2 mb-2 p-3 rounded-xl bg-[var(--bg-secondary)] border border-[var(--border)]"
          >
            <div className="text-[10px] font-semibold text-[var(--text-muted)] uppercase tracking-widest mb-2">
              Index Status
            </div>
            <div className="grid grid-cols-2 gap-2">
              <div className="text-center">
                <div className="text-base font-bold text-[var(--text-primary)]">{documentCount}</div>
                <div className="text-[10px] text-[var(--text-muted)]">Documents</div>
              </div>
              <div className="text-center">
                <div className="text-base font-bold text-emerald-500">{chunkCount.toLocaleString()}</div>
                <div className="text-[10px] text-[var(--text-muted)]">Chunks</div>
              </div>
            </div>
            <div className="flex items-center gap-1.5 mt-2.5 pt-2.5 border-t border-[var(--border)]">
              <span className="status-dot online" />
              <span className="text-[11px] text-emerald-600 dark:text-emerald-400 font-medium">All systems operational</span>
            </div>
          </motion.div>
        )}
      </AnimatePresence>

      {/* Collapse toggle */}
      <button
        onClick={onToggleCollapse}
        className="absolute -right-3 top-[4.5rem] w-6 h-6 rounded-full bg-[var(--bg-surface)] border border-[var(--border)] flex items-center justify-center shadow-sm hover:bg-[var(--bg-secondary)] transition-colors z-20"
      >
        {collapsed
          ? <ChevronRight className="w-3 h-3 text-[var(--text-muted)]" />
          : <ChevronLeft className="w-3 h-3 text-[var(--text-muted)]" />}
      </button>
    </motion.aside>
  );
}
