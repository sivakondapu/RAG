import { useState } from "react";
import { motion } from "framer-motion";
import { Cpu, Database, Key, Bell, Shield, Sliders, ChevronRight, Save, Eye, EyeOff } from "lucide-react";
import { Button } from "../ui/button";
import { Badge } from "../ui/badge";
import { cn } from "../../lib/utils";

const sections = [
  { id: "llm", label: "LLM Configuration", icon: Cpu },
  { id: "vector", label: "Vector Store", icon: Database },
  { id: "retrieval", label: "Retrieval Settings", icon: Sliders },
  { id: "security", label: "Security & Auth", icon: Shield },
  { id: "notifications", label: "Notifications", icon: Bell },
];

export function SettingsView() {
  const [activeSection, setActiveSection] = useState("llm");
  const [showKey, setShowKey] = useState(false);
  const [llmProvider, setLlmProvider] = useState("ollama");
  const [chunkSize, setChunkSize] = useState(512);
  const [overlap, setOverlap] = useState(64);
  const [topK, setTopK] = useState(6);

  return (
    <div className="flex flex-1 overflow-hidden">
      {/* Sidebar nav */}
      <div className="w-48 flex-shrink-0 border-r border-[var(--border)] bg-[var(--bg-secondary)]/40 py-3 px-2">
        {sections.map((s) => {
          const Icon = s.icon;
          const active = activeSection === s.id;
          return (
            <button
              key={s.id}
              onClick={() => setActiveSection(s.id)}
              className={cn("nav-item w-full text-left mb-0.5", active && "active")}
            >
              <Icon className={cn("w-4 h-4 flex-shrink-0", active ? "text-emerald-500" : "text-[var(--text-muted)]")} />
              {s.label}
            </button>
          );
        })}
      </div>

      {/* Content */}
      <div className="flex-1 overflow-y-auto custom-scroll p-6">
        {activeSection === "llm" && (
          <LLMSection
            provider={llmProvider}
            onProvider={setLlmProvider}
            showKey={showKey}
            onToggleKey={() => setShowKey(!showKey)}
          />
        )}
        {activeSection === "vector" && <VectorSection />}
        {activeSection === "retrieval" && (
          <RetrievalSection
            chunkSize={chunkSize}
            overlap={overlap}
            topK={topK}
            onChunkSize={setChunkSize}
            onOverlap={setOverlap}
            onTopK={setTopK}
          />
        )}
        {activeSection === "security" && <SecuritySection />}
        {activeSection === "notifications" && <NotificationsSection />}
      </div>
    </div>
  );
}

function SectionHeader({ title, desc }: { title: string; desc: string }) {
  return (
    <div className="mb-6">
      <h3 className="text-[16px] font-bold text-[var(--text-primary)]">{title}</h3>
      <p className="text-[13px] text-[var(--text-muted)] mt-0.5">{desc}</p>
    </div>
  );
}

function SettingRow({ label, desc, children }: { label: string; desc?: string; children: React.ReactNode }) {
  return (
    <div className="flex items-center justify-between py-3 border-b border-[var(--border)] last:border-0">
      <div className="flex-1 mr-4">
        <div className="text-[13px] font-medium text-[var(--text-primary)]">{label}</div>
        {desc && <div className="text-[11px] text-[var(--text-muted)] mt-0.5">{desc}</div>}
      </div>
      {children}
    </div>
  );
}

function Toggle({ checked, onChange }: { checked: boolean; onChange: (v: boolean) => void }) {
  return (
    <button
      onClick={() => onChange(!checked)}
      className={cn(
        "relative w-9 h-5 rounded-full transition-colors duration-200",
        checked ? "bg-emerald-500" : "bg-[var(--bg-tertiary)]"
      )}
    >
      <motion.div
        animate={{ x: checked ? 16 : 2 }}
        transition={{ type: "spring", stiffness: 500, damping: 30 }}
        className="absolute top-0.5 w-4 h-4 rounded-full bg-white shadow-sm"
      />
    </button>
  );
}

function LLMSection({ provider, onProvider, showKey, onToggleKey }: {
  provider: string; onProvider: (v: string) => void; showKey: boolean; onToggleKey: () => void;
}) {
  const [streaming, setStreaming] = useState(true);
  const [temp, setTemp] = useState(0.1);

  return (
    <div className="max-w-2xl">
      <SectionHeader title="LLM Configuration" desc="Configure language model providers and generation settings" />

      <div className="ent-card mb-4">
        <div className="px-4 py-3 border-b border-[var(--border)]">
          <span className="text-[12px] font-semibold text-[var(--text-muted)] uppercase tracking-wide">Provider</span>
        </div>
        <div className="p-4 grid grid-cols-3 gap-2">
          {[
            { id: "ollama", label: "Ollama", badge: "Local", badgeVariant: "success" as const },
            { id: "openai", label: "OpenAI", badge: "API", badgeVariant: "info" as const },
            { id: "anthropic", label: "Anthropic", badge: "API", badgeVariant: "purple" as const },
          ].map((p) => (
            <button
              key={p.id}
              onClick={() => onProvider(p.id)}
              className={cn(
                "p-3 rounded-xl border text-center transition-all",
                provider === p.id
                  ? "border-emerald-400 bg-emerald-50 dark:bg-emerald-900/20"
                  : "border-[var(--border)] hover:border-emerald-300 dark:hover:border-emerald-700"
              )}
            >
              <div className="text-[13px] font-semibold text-[var(--text-primary)] mb-1">{p.label}</div>
              <Badge variant={p.badgeVariant}>{p.badge}</Badge>
            </button>
          ))}
        </div>
        <div className="px-4 pb-4 space-y-0">
          {provider !== "ollama" && (
            <SettingRow label="API Key" desc="Your API key for authentication">
              <div className="flex items-center gap-2">
                <input
                  type={showKey ? "text" : "password"}
                  placeholder="sk-..."
                  className="w-44 px-3 py-1.5 text-[12px] rounded-lg bg-[var(--bg-secondary)] border border-[var(--border)] text-[var(--text-primary)] placeholder:text-[var(--text-muted)] outline-none focus:border-emerald-400 transition-colors"
                />
                <button onClick={onToggleKey} className="w-7 h-7 rounded-md flex items-center justify-center text-[var(--text-muted)] hover:bg-[var(--bg-secondary)] transition-colors">
                  {showKey ? <EyeOff className="w-3.5 h-3.5" /> : <Eye className="w-3.5 h-3.5" />}
                </button>
              </div>
            </SettingRow>
          )}
          <SettingRow label="Model" desc="Language model to use for generation">
            <select className="px-3 py-1.5 text-[12px] rounded-lg bg-[var(--bg-secondary)] border border-[var(--border)] text-[var(--text-primary)] outline-none focus:border-emerald-400">
              {provider === "ollama" && <><option>llama3.2</option><option>mistral</option><option>gemma2</option></>}
              {provider === "openai" && <><option>gpt-4o</option><option>gpt-4o-mini</option><option>gpt-4-turbo</option></>}
              {provider === "anthropic" && <><option>claude-sonnet-4-6</option><option>claude-haiku-4-5</option></>}
            </select>
          </SettingRow>
          <SettingRow label="Temperature" desc={`Controls response creativity (${temp})`}>
            <input type="range" min="0" max="1" step="0.05" value={temp}
              onChange={e => setTemp(parseFloat(e.target.value))}
              className="w-28 accent-emerald-500" />
          </SettingRow>
          <SettingRow label="Streaming" desc="Enable token streaming for real-time responses">
            <Toggle checked={streaming} onChange={setStreaming} />
          </SettingRow>
        </div>
      </div>

      <Button size="sm">
        <Save className="w-3.5 h-3.5" />
        Save Configuration
      </Button>
    </div>
  );
}

function VectorSection() {
  return (
    <div className="max-w-2xl">
      <SectionHeader title="Vector Store" desc="ChromaDB collection and embedding settings" />
      <div className="ent-card">
        <div className="p-4 space-y-0">
          <SettingRow label="Collection Name" desc="ChromaDB collection identifier">
            <input defaultValue="enterprise_rag_docs" className="w-44 px-3 py-1.5 text-[12px] rounded-lg bg-[var(--bg-secondary)] border border-[var(--border)] text-[var(--text-primary)] outline-none focus:border-emerald-400 transition-colors" />
          </SettingRow>
          <SettingRow label="Embedding Model" desc="Model used to encode document chunks">
            <select className="w-44 px-3 py-1.5 text-[12px] rounded-lg bg-[var(--bg-secondary)] border border-[var(--border)] text-[var(--text-primary)] outline-none focus:border-emerald-400">
              <option>BAAI/bge-small-en-v1.5</option>
              <option>all-MiniLM-L6-v2</option>
              <option>text-embedding-3-small</option>
            </select>
          </SettingRow>
          <SettingRow label="Distance Metric" desc="Similarity measure for vector search">
            <select className="w-44 px-3 py-1.5 text-[12px] rounded-lg bg-[var(--bg-secondary)] border border-[var(--border)] text-[var(--text-primary)] outline-none focus:border-emerald-400">
              <option>Cosine</option><option>L2</option><option>IP</option>
            </select>
          </SettingRow>
        </div>
      </div>
    </div>
  );
}

function RetrievalSection({ chunkSize, overlap, topK, onChunkSize, onOverlap, onTopK }: {
  chunkSize: number; overlap: number; topK: number;
  onChunkSize: (v: number) => void; onOverlap: (v: number) => void; onTopK: (v: number) => void;
}) {
  const [hybridSearch, setHybridSearch] = useState(true);
  const [reranking, setReranking] = useState(true);

  return (
    <div className="max-w-2xl">
      <SectionHeader title="Retrieval Settings" desc="Configure chunking, search, and re-ranking parameters" />
      <div className="ent-card mb-4">
        <div className="p-4 space-y-0">
          <SettingRow label="Chunk Size" desc={`Characters per chunk (${chunkSize})`}>
            <input type="range" min={128} max={2048} step={64} value={chunkSize}
              onChange={e => onChunkSize(+e.target.value)} className="w-28 accent-emerald-500" />
          </SettingRow>
          <SettingRow label="Chunk Overlap" desc={`Overlap between adjacent chunks (${overlap})`}>
            <input type="range" min={0} max={256} step={16} value={overlap}
              onChange={e => onOverlap(+e.target.value)} className="w-28 accent-emerald-500" />
          </SettingRow>
          <SettingRow label="Top-K" desc={`Number of chunks to retrieve (${topK})`}>
            <input type="range" min={1} max={20} value={topK}
              onChange={e => onTopK(+e.target.value)} className="w-28 accent-emerald-500" />
          </SettingRow>
          <SettingRow label="Hybrid Search" desc="Combine dense + sparse (BM25) retrieval">
            <Toggle checked={hybridSearch} onChange={setHybridSearch} />
          </SettingRow>
          <SettingRow label="Re-ranking" desc="Cross-encoder re-ranking for improved precision">
            <Toggle checked={reranking} onChange={setReranking} />
          </SettingRow>
        </div>
      </div>
      <Button size="sm"><Save className="w-3.5 h-3.5" />Save Settings</Button>
    </div>
  );
}

function SecuritySection() {
  const [apiAuth, setApiAuth] = useState(false);
  const [auditLog, setAuditLog] = useState(true);

  return (
    <div className="max-w-2xl">
      <SectionHeader title="Security & Auth" desc="API authentication and audit logging" />
      <div className="ent-card">
        <div className="p-4 space-y-0">
          <SettingRow label="API Authentication" desc="Require API key for all requests">
            <Toggle checked={apiAuth} onChange={setApiAuth} />
          </SettingRow>
          <SettingRow label="Audit Logging" desc="Log all queries and responses">
            <Toggle checked={auditLog} onChange={setAuditLog} />
          </SettingRow>
          <SettingRow label="CORS Origins" desc="Allowed origins for cross-origin requests">
            <input defaultValue="http://localhost:5173" className="w-56 px-3 py-1.5 text-[12px] rounded-lg bg-[var(--bg-secondary)] border border-[var(--border)] text-[var(--text-primary)] outline-none focus:border-emerald-400 transition-colors" />
          </SettingRow>
        </div>
      </div>
    </div>
  );
}

function NotificationsSection() {
  const [ingestion, setIngestion] = useState(true);
  const [errors, setErrors] = useState(true);

  return (
    <div className="max-w-2xl">
      <SectionHeader title="Notifications" desc="Configure system notification preferences" />
      <div className="ent-card">
        <div className="p-4 space-y-0">
          <SettingRow label="Ingestion Complete" desc="Notify when document indexing finishes">
            <Toggle checked={ingestion} onChange={setIngestion} />
          </SettingRow>
          <SettingRow label="Errors & Failures" desc="Alert on ingestion or query errors">
            <Toggle checked={errors} onChange={setErrors} />
          </SettingRow>
        </div>
      </div>
    </div>
  );
}
