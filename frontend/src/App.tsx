import { useEffect, useMemo, useState } from "react";
import { AnimatePresence, motion } from "framer-motion";
import { PanelRightOpen, PanelRightClose } from "lucide-react";
import { useUser } from "@clerk/clerk-react";
import { SignInForm } from "./components/SignInForm";

import {
  deleteDocument,
  getVectorStats,
  indexSyntheticData,
  listDocuments,
  queryRag,
  uploadDocuments,
} from "./api/client";
import { Sidebar, type ViewType } from "./components/layout/Sidebar";
import { Header } from "./components/layout/Header";
import { RightPanel, type RightTab } from "./components/layout/RightPanel";
import { DashboardView } from "./components/views/DashboardView";
import { ChatView, type ExtendedMessage } from "./components/views/ChatView";
import { SourcesView } from "./components/views/SourcesView";
import { AgentsView } from "./components/views/AgentsView";
import { ObservabilityView } from "./components/views/ObservabilityView";
import { KnowledgeGraphView } from "./components/views/KnowledgeGraphView";
import { SettingsView } from "./components/views/SettingsView";
import { CollectionsView } from "./components/views/CollectionsView";

import type { ChatMessage, DocumentFileSummary, UploadResponse, VectorStatsResponse } from "./types/api";

const THEME_KEY = "rag_enterprise_theme";

export default function App() {
  const { isSignedIn, isLoaded, user } = useUser();

  // Show loading state while Clerk initializes
  if (!isLoaded) {
    return (
      <div className="flex items-center justify-center h-screen bg-gray-50 dark:bg-gray-950">
        <div className="text-center">
          <div className="animate-spin rounded-full h-12 w-12 border-b-2 border-blue-600 mx-auto mb-4"></div>
          <p className="text-gray-600 dark:text-gray-400">Loading...</p>
        </div>
      </div>
    );
  }

  // Show sign-in if not authenticated
  if (!isSignedIn) {
    return (
      <div className="flex items-center justify-center h-screen bg-gray-50 dark:bg-gray-950">
        <div className="w-full max-w-md">
          <SignInForm />
        </div>
      </div>
    );
  }

  // Main app only visible when signed in
  return <MainApp user={user} />;
}

function MainApp({ user }: { user: any }) {
  // Layout state
  const [activeView, setActiveView] = useState<ViewType>("dashboard");
  const [darkMode, setDarkMode] = useState(false);
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false);
  const [rightPanelOpen, setRightPanelOpen] = useState(false);
  const [rightTab, setRightTab] = useState<RightTab>("sources");

  // Data state
  const [documents, setDocuments] = useState<DocumentFileSummary[]>([]);
  const [stats, setStats] = useState<VectorStatsResponse | null>(null);
  const [messages, setMessages] = useState<ExtendedMessage[]>([]);
  const [isUploading, setIsUploading] = useState(false);
  const [isChatLoading, setIsChatLoading] = useState(false);
  const [uploadProgress, setUploadProgress] = useState<number | null>(null);
  const [lastResult, setLastResult] = useState<UploadResponse | null>(null);

  // Theme init
  useEffect(() => {
    const stored = localStorage.getItem(THEME_KEY);
    const prefersDark = window.matchMedia("(prefers-color-scheme: dark)").matches;
    const dark = stored ? stored === "dark" : prefersDark;
    setDarkMode(dark);
    document.documentElement.classList.toggle("dark", dark);
  }, []);

  useEffect(() => {
    document.documentElement.classList.toggle("dark", darkMode);
    localStorage.setItem(THEME_KEY, darkMode ? "dark" : "light");
  }, [darkMode]);

  // Bootstrap data + poll for externally-added documents every 15s
  useEffect(() => {
    Promise.all([refreshStats(), refreshDocuments()]).catch(() => {});
    const interval = setInterval(() => refreshDocuments(), 15000);
    return () => clearInterval(interval);
  }, []);

  // Upload progress ticker
  useEffect(() => {
    if (!isUploading) return;
    setUploadProgress(5);
    const timer = setInterval(() => {
      setUploadProgress(prev => (prev != null && prev < 88 ? prev + Math.random() * 8 + 4 : prev));
    }, 300);
    return () => clearInterval(timer);
  }, [isUploading]);

  const refreshStats = async () => {
    try {
      const r = await getVectorStats();
      setStats(r);
    } catch {}
  };

  const refreshDocuments = async () => {
    try {
      const r = await listDocuments();
      setDocuments(r.documents);
    } catch {}
  };

  const handleUpload = async (files: File[], options?: { department?: string; allowedGroups?: string }) => {
    setIsUploading(true);
    setLastResult(null);
    try {
      const result = await uploadDocuments(files, options);
      setLastResult(result);
      setUploadProgress(100);
      await Promise.all([refreshStats(), refreshDocuments()]);
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Upload failed";
      pushError(msg);
    } finally {
      setIsUploading(false);
      setTimeout(() => setUploadProgress(null), 800);
    }
  };

  const handleIndexSynthetic = async () => {
    setIsUploading(true);
    setLastResult(null);
    try {
      const result = await indexSyntheticData();
      setLastResult(result);
      setUploadProgress(100);
      await Promise.all([refreshStats(), refreshDocuments()]);
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Indexing failed";
      pushError(msg);
    } finally {
      setIsUploading(false);
      setTimeout(() => setUploadProgress(null), 800);
    }
  };

  const handleAsk = async (question: string) => {
    const userMsg: ExtendedMessage = {
      role: "user",
      content: question,
      timestamp: new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }),
    };
    const history: ChatMessage[] = [...messages, userMsg].map(({ role, content }) => ({ role, content }));
    setMessages(prev => [...prev, userMsg]);
    setIsChatLoading(true);
    setRightPanelOpen(true);
    setRightTab("sources");
    try {
      const response = await queryRag(question, history);
      setMessages(prev => [
        ...prev,
        {
          role: "assistant",
          content: response.answer,
          sources: response.sources,
          llmMode: response.llm_mode,
          retrievedChunks: response.retrieved_chunks,
          timestamp: new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }),
        },
      ]);
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Query failed";
      pushError(msg);
    } finally {
      setIsChatLoading(false);
    }
  };

  const handleDeleteDocument = async (id: string) => {
    try {
      await deleteDocument(id);
      await Promise.all([refreshStats(), refreshDocuments()]);
    } catch (err) {
      pushError(err instanceof Error ? err.message : "Delete failed");
    }
  };

  const pushError = (msg: string) => {
    setMessages(prev => [
      ...prev,
      { role: "assistant", content: `⚠️ ${msg}`, timestamp: new Date().toLocaleTimeString() },
    ]);
  };

  const latestSources = useMemo(() => {
    return [...messages].reverse().find(m => m.role === "assistant" && m.sources?.length)?.sources ?? [];
  }, [messages]);

  const llmMode = useMemo(() => {
    return [...messages].reverse().find(m => m.role === "assistant" && m.llmMode)?.llmMode ?? "";
  }, [messages]);

  const navigateTo = (view: ViewType) => {
    setActiveView(view);
    if (view === "chat") setRightPanelOpen(true);
  };

  return (
    <div className="flex flex-col h-full">
      {/* Top header */}
      <Header
        darkMode={darkMode}
        onToggleDark={() => setDarkMode(d => !d)}
        collectionName={stats?.collection_name ?? "enterprise_rag_docs"}
        documentCount={documents.length}
        chunkCount={stats?.total_chunks ?? 0}
        llmMode={llmMode}
        activeView={activeView}
      />

      {/* Body row */}
      <div className="flex flex-1 overflow-hidden">
        {/* Left sidebar */}
        <Sidebar
          activeView={activeView}
          onNavigate={navigateTo}
          collapsed={sidebarCollapsed}
          onToggleCollapse={() => setSidebarCollapsed(c => !c)}
          documentCount={documents.length}
          chunkCount={stats?.total_chunks ?? 0}
        />

        {/* Main content */}
        <main className="flex flex-col flex-1 overflow-hidden relative">
          {/* Right panel toggle */}
          <button
            onClick={() => setRightPanelOpen(p => !p)}
            className="absolute top-3 right-3 z-10 w-7 h-7 rounded-lg flex items-center justify-center bg-[var(--bg-surface)] border border-[var(--border)] text-[var(--text-muted)] hover:bg-[var(--bg-secondary)] hover:text-[var(--text-primary)] transition-colors shadow-sm"
            title={rightPanelOpen ? "Close panel" : "Open context panel"}
          >
            {rightPanelOpen
              ? <PanelRightClose className="w-3.5 h-3.5" />
              : <PanelRightOpen className="w-3.5 h-3.5" />}
          </button>

          {/* Animated view switcher */}
          <AnimatePresence mode="wait">
            <motion.div
              key={activeView}
              initial={{ opacity: 0, y: 6 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0, y: -6 }}
              transition={{ duration: 0.18 }}
              className="flex flex-col flex-1 overflow-hidden"
            >
              {activeView === "dashboard" && (
                <DashboardView
                  documents={documents}
                  stats={stats}
                  onNavigate={navigateTo}
                  onUpload={handleUpload}
                  isUploading={isUploading}
                />
              )}
              {activeView === "chat" && (
                <ChatView
                  messages={messages}
                  isLoading={isChatLoading}
                  onAsk={handleAsk}
                  documentCount={documents.length}
                  llmMode={llmMode}
                />
              )}
              {activeView === "sources" && (
                <SourcesView
                  documents={documents}
                  onUpload={handleUpload}
                  onIndexSynthetic={handleIndexSynthetic}
                  onDelete={handleDeleteDocument}
                  onRefresh={refreshDocuments}
                  isUploading={isUploading}
                  uploadProgress={uploadProgress}
                  lastResult={lastResult}
                />
              )}
              {activeView === "collections" && <CollectionsView />}
              {activeView === "agents" && <AgentsView />}
              {activeView === "graph" && <KnowledgeGraphView />}
              {activeView === "observability" && <ObservabilityView stats={stats} />}
              {activeView === "settings" && <SettingsView />}
            </motion.div>
          </AnimatePresence>
        </main>

        {/* Right panel */}
        <RightPanel
          activeTab={rightTab}
          onTabChange={setRightTab}
          sources={latestSources}
          isOpen={rightPanelOpen}
          onClose={() => setRightPanelOpen(false)}
          stats={stats}
          isLoading={isChatLoading}
          llmMode={llmMode}
        />
      </div>
    </div>
  );
}
