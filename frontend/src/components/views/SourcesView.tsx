import { useState, useRef, useCallback } from "react";
import { motion, AnimatePresence } from "framer-motion";
import {
  UploadCloud, FileText, Image, Table2, FileJson,
  Trash2, Download, Search, CheckCircle2, XCircle,
  Clock, ChevronDown, ChevronRight, Cpu, Database,
  FileSpreadsheet, RefreshCw, Layers, Zap, Eye
} from "lucide-react";
import { Button } from "../ui/button";
import { Badge } from "../ui/badge";
import { Progress } from "../ui/progress";
import type { DocumentFileSummary, UploadResponse } from "../../types/api";
import { downloadDocument } from "../../api/client";
import { cn } from "../../lib/utils";

const DEPARTMENTS = [
  "general", "hr", "finance", "legal", "it",
  "compliance", "travel", "procurement", "admin",
];

const DEPT_LABELS: Record<string, string> = {
  general: "* general (all users)",
  hr: "HR", finance: "Finance", legal: "Legal", it: "IT",
  compliance: "Compliance", travel: "Travel", procurement: "Procurement", admin: "Admin",
};

interface UploadOptions {
  department?: string;
  allowedGroups?: string;
}

interface SourcesViewProps {
  documents: DocumentFileSummary[];
  onUpload: (files: File[], options?: UploadOptions) => void;
  onIndexSynthetic: () => void;
  onDelete: (id: string) => void;
  onRefresh: () => void;
  isUploading: boolean;
  uploadProgress: number | null;
  lastResult?: UploadResponse | null;
}

const PIPELINE_STEPS = [
  { label: "Upload", icon: UploadCloud },
  { label: "Parse", icon: FileText },
  { label: "OCR", icon: Eye },
  { label: "Chunk", icon: Layers },
  { label: "Embed", icon: Cpu },
  { label: "Index", icon: Database },
  { label: "Ready", icon: CheckCircle2 },
];

const ACCEPT = ".pdf,.docx,.doc,.xlsx,.xls,.csv,.txt,.md,.json,.png,.jpg,.jpeg,.webp,.heic";

function getFileIcon(fileName: string) {
  const ext = fileName.split(".").pop()?.toLowerCase();
  if (["png", "jpg", "jpeg", "webp", "heic"].includes(ext ?? "")) return Image;
  if (["xlsx", "xls", "csv"].includes(ext ?? "")) return FileSpreadsheet;
  if (ext === "json") return FileJson;
  return FileText;
}

function formatBytes(bytes: number) {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

function timeAgo(dateStr: string) {
  const d = new Date(dateStr);
  const diff = (Date.now() - d.getTime()) / 1000;
  if (diff < 60) return "just now";
  if (diff < 3600) return `${Math.floor(diff / 60)}m ago`;
  if (diff < 86400) return `${Math.floor(diff / 3600)}h ago`;
  return `${Math.floor(diff / 86400)}d ago`;
}

export function SourcesView({ documents, onUpload, onIndexSynthetic, onDelete, onRefresh, isUploading, uploadProgress, lastResult }: SourcesViewProps) {
  const [dragging, setDragging] = useState(false);
  const [isRefreshing, setIsRefreshing] = useState(false);
  const [selectedFiles, setSelectedFiles] = useState<File[]>([]);
  const [search, setSearch] = useState("");
  const [expandedId, setExpandedId] = useState<string | null>(null);
  const [department, setDepartment] = useState("general");
  const [allowedDepts, setAllowedDepts] = useState<string[]>(["general"]);
  const inputRef = useRef<HTMLInputElement>(null);

  const toggleAllowedDept = (dept: string) => {
    if (dept === "general") {
      setAllowedDepts(["general"]);
      return;
    }
    setAllowedDepts(prev => {
      const withoutGeneral = prev.filter(d => d !== "general");
      if (prev.includes(dept)) {
        const next = withoutGeneral.filter(d => d !== dept);
        return next.length === 0 ? ["general"] : next;
      }
      return [...withoutGeneral, dept];
    });
  };

  const handleDepartmentChange = (e: React.ChangeEvent<HTMLSelectElement>) => {
    const val = e.target.value;
    setDepartment(val);
    if (val === "general") setAllowedDepts(["general"]);
  };

  const pipelineStep = uploadProgress == null
    ? -1
    : uploadProgress < 100
      ? Math.floor((uploadProgress / 100) * (PIPELINE_STEPS.length - 1))
      : PIPELINE_STEPS.length - 1;

  const handleDrop = useCallback((e: React.DragEvent) => {
    e.preventDefault();
    setDragging(false);
    const files = Array.from(e.dataTransfer.files);
    if (files.length) setSelectedFiles(files);
  }, []);

  const handleFileChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    const files = Array.from(e.target.files ?? []);
    if (files.length) setSelectedFiles(files);
    e.target.value = "";
  };

  const handleUpload = () => {
    if (selectedFiles.length) {
      const computedGroups = allowedDepts.includes("general") || allowedDepts.length === 0
        ? "*"
        : "|" + allowedDepts.join("|") + "|";
      onUpload(selectedFiles, { department, allowedGroups: computedGroups });
      setSelectedFiles([]);
    }
  };

  const filtered = documents.filter(d =>
    d.file_name.toLowerCase().includes(search.toLowerCase())
  );

  return (
    <div className="flex-1 overflow-y-auto custom-scroll">
      <div className="max-w-5xl mx-auto px-6 py-6 space-y-5">
        {/* Header */}
        <div>
          <h2 className="text-[18px] font-bold text-[var(--text-primary)]">Knowledge Ingestion Center</h2>
          <p className="text-[13px] text-[var(--text-muted)] mt-0.5">
            Upload, parse, and index enterprise documents for AI-powered retrieval
          </p>
        </div>

        {/* Upload zone */}
        <motion.div
          onDragEnter={(e) => { e.preventDefault(); setDragging(true); }}
          onDragLeave={() => setDragging(false)}
          onDragOver={(e) => e.preventDefault()}
          onDrop={handleDrop}
          onClick={() => !selectedFiles.length && inputRef.current?.click()}
          animate={{ borderColor: dragging ? "#10b981" : undefined }}
          className={cn(
            "rounded-2xl border-2 border-dashed p-8 text-center cursor-pointer transition-all duration-200",
            dragging
              ? "border-emerald-400 bg-emerald-50/80 dark:bg-emerald-900/15"
              : "border-[var(--border)] hover:border-emerald-300 dark:hover:border-emerald-700 bg-[var(--bg-surface)] hover:bg-[var(--bg-secondary)]/30"
          )}
        >
          <input ref={inputRef} type="file" multiple accept={ACCEPT} className="hidden" onChange={handleFileChange} />

          {selectedFiles.length === 0 ? (
            <>
              <div className={cn(
                "w-14 h-14 rounded-2xl flex items-center justify-center mx-auto mb-4 transition-all duration-300",
                dragging
                  ? "bg-gradient-to-br from-emerald-500 to-teal-500 shadow-[0_8px_20px_rgba(16,185,129,0.35)] scale-110"
                  : "bg-[var(--bg-secondary)] border border-[var(--border)]"
              )}>
                <UploadCloud className={cn("w-6 h-6 transition-colors", dragging ? "text-white" : "text-[var(--text-muted)]")} strokeWidth={1.8} />
              </div>
              <p className="text-[15px] font-semibold text-[var(--text-primary)] mb-1">
                {dragging ? "Drop files to upload" : "Drag & drop files here"}
              </p>
              <p className="text-[12px] text-[var(--text-muted)] mb-3">
                or click to browse · PDF, Word, Excel, CSV, Images, JSON, Markdown
              </p>
              <div className="flex flex-wrap justify-center gap-1.5">
                {["PDF", "DOCX", "XLSX", "CSV", "PNG", "JPG", "MD", "JSON"].map((ext) => (
                  <span key={ext} className="px-2 py-0.5 rounded-md bg-[var(--bg-secondary)] border border-[var(--border)] text-[10px] font-medium text-[var(--text-muted)]">
                    .{ext.toLowerCase()}
                  </span>
                ))}
              </div>
            </>
          ) : (
            <div onClick={(e) => e.stopPropagation()}>
              <div className="text-[13px] font-semibold text-[var(--text-primary)] mb-3">
                {selectedFiles.length} file{selectedFiles.length > 1 ? "s" : ""} selected
              </div>
              <div className="flex flex-wrap justify-center gap-2 mb-4 max-h-24 overflow-y-auto custom-scroll">
                {selectedFiles.map((f, i) => {
                  const Icon = getFileIcon(f.name);
                  return (
                    <div key={i} className="flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg bg-[var(--bg-secondary)] border border-[var(--border)] text-[12px]">
                      <Icon className="w-3.5 h-3.5 text-[var(--text-muted)]" />
                      <span className="text-[var(--text-primary)] max-w-[120px] truncate">{f.name}</span>
                      <span className="text-[var(--text-muted)]">{formatBytes(f.size)}</span>
                    </div>
                  );
                })}
              </div>
              {/* Upload options */}
              <div className="flex flex-col items-center gap-3 mb-4">
                {/* Row 1: Department */}
                <div className="flex flex-col items-start gap-1">
                  <label className="text-[11px] font-medium text-[var(--text-muted)] uppercase tracking-wide">Department</label>
                  <select
                    value={department}
                    onChange={handleDepartmentChange}
                    className="text-[12px] rounded-lg border border-[var(--border)] bg-[var(--bg-secondary)] text-[var(--text-primary)] px-2.5 py-1.5 focus:outline-none focus:ring-1 focus:ring-emerald-500"
                  >
                    {DEPARTMENTS.map((d) => (
                      <option key={d} value={d}>{d}</option>
                    ))}
                  </select>
                </div>

                {/* Row 2: Allowed Departments multi-select */}
                <div className="flex flex-col items-start gap-1.5 w-full max-w-sm">
                  <label className="text-[11px] font-medium text-[var(--text-muted)] uppercase tracking-wide">
                    Allowed Departments
                  </label>
                  <div className="flex flex-wrap gap-1.5">
                    {DEPARTMENTS.map((dept) => {
                      const isGeneral = dept === "general";
                      const selected = allowedDepts.includes(dept);
                      const dimmed = !isGeneral && allowedDepts.includes("general");
                      return (
                        <button
                          key={dept}
                          type="button"
                          onClick={() => toggleAllowedDept(dept)}
                          className={cn(
                            "px-2.5 py-1 rounded-full text-[11px] font-medium transition-all border",
                            selected
                              ? isGeneral
                                ? "bg-emerald-500 border-emerald-500 text-white shadow-sm"
                                : "bg-blue-500 border-blue-500 text-white shadow-sm"
                              : dimmed
                                ? "opacity-30 bg-[var(--bg-secondary)] border-[var(--border)] text-[var(--text-muted)]"
                                : "bg-[var(--bg-secondary)] border-[var(--border)] text-[var(--text-muted)] hover:border-blue-400 hover:text-[var(--text-primary)]"
                          )}
                        >
                          {DEPT_LABELS[dept] ?? dept}
                        </button>
                      );
                    })}
                  </div>
                  <span className="text-[10px] text-[var(--text-muted)]">
                    {allowedDepts.includes("general")
                      ? "Accessible to all users"
                      : `Restricted to: ${allowedDepts.join(", ")}`}
                  </span>
                </div>
              </div>

              <div className="flex justify-center gap-2">
                <Button variant="secondary" size="sm" onClick={() => setSelectedFiles([])}>Clear</Button>
                <Button size="sm" onClick={handleUpload} loading={isUploading}>
                  Upload & Index {selectedFiles.length} file{selectedFiles.length > 1 ? "s" : ""}
                </Button>
              </div>
            </div>
          )}
        </motion.div>

        {/* Processing pipeline */}
        <AnimatePresence>
          {(isUploading || (lastResult && uploadProgress === null)) && (
            <motion.div
              initial={{ opacity: 0, height: 0 }}
              animate={{ opacity: 1, height: "auto" }}
              exit={{ opacity: 0, height: 0 }}
              className="ent-card p-5"
            >
              <div className="flex items-center justify-between mb-4">
                <span className="text-[13px] font-semibold text-[var(--text-primary)]">Processing Pipeline</span>
                {isUploading && <Badge variant="info" dot>Processing</Badge>}
                {!isUploading && lastResult && <Badge variant="success" dot>Complete</Badge>}
              </div>

              {isUploading && uploadProgress != null && (
                <Progress value={uploadProgress} animated className="mb-4" />
              )}

              <div className="flex items-center justify-between">
                {PIPELINE_STEPS.map((step, i) => {
                  const Icon = step.icon;
                  const isDone = !isUploading ? true : i < pipelineStep;
                  const isActive = isUploading && i === pipelineStep;
                  return (
                    <div key={step.label} className="flex items-center flex-1">
                      <div className="flex flex-col items-center gap-1.5 flex-shrink-0">
                        <motion.div
                          animate={isActive ? { scale: [1, 1.1, 1] } : {}}
                          transition={{ repeat: Infinity, duration: 1.2 }}
                          className={cn(
                            "w-9 h-9 rounded-xl flex items-center justify-center border transition-all duration-300",
                            isDone
                              ? "bg-gradient-to-br from-emerald-500 to-teal-500 border-transparent shadow-[0_4px_12px_rgba(16,185,129,0.3)]"
                              : isActive
                                ? "bg-gradient-to-br from-blue-500 to-indigo-500 border-transparent shadow-[0_4px_12px_rgba(59,130,246,0.3)]"
                                : "bg-[var(--bg-secondary)] border-[var(--border)]"
                          )}
                        >
                          <Icon className={cn("w-4 h-4", (isDone || isActive) ? "text-white" : "text-[var(--text-muted)]")} strokeWidth={1.8} />
                        </motion.div>
                        <span className={cn("text-[10px] font-medium", isDone ? "text-emerald-500" : isActive ? "text-blue-500" : "text-[var(--text-muted)]")}>
                          {step.label}
                        </span>
                      </div>
                      {i < PIPELINE_STEPS.length - 1 && (
                        <div className={cn("pipeline-connector", isDone && "done")} />
                      )}
                    </div>
                  );
                })}
              </div>

              {!isUploading && lastResult && (
                <div className="mt-4 pt-4 border-t border-[var(--border)] grid grid-cols-3 gap-3 text-center">
                  <div>
                    <div className="text-base font-bold text-[var(--text-primary)]">{lastResult.files?.length ?? 0}</div>
                    <div className="text-[11px] text-[var(--text-muted)]">Files processed</div>
                  </div>
                  <div>
                    <div className="text-base font-bold text-emerald-500">{lastResult.total_chunks_added ?? 0}</div>
                    <div className="text-[11px] text-[var(--text-muted)]">Chunks added</div>
                  </div>
                  <div>
                    <div className="text-base font-bold text-[var(--text-primary)]">{lastResult.files?.filter(f => f.status === "success").length ?? 0}</div>
                    <div className="text-[11px] text-[var(--text-muted)]">Successful</div>
                  </div>
                </div>
              )}
            </motion.div>
          )}
        </AnimatePresence>

        {/* Synthetic data */}
        <div className="ent-card p-4">
          <div className="flex items-center justify-between">
            <div>
              <div className="text-[13px] font-semibold text-[var(--text-primary)]">Index Synthetic Dataset</div>
              <div className="text-[12px] text-[var(--text-muted)] mt-0.5">
                Load pre-built enterprise HR, Finance, Legal & IT documents for demo
              </div>
            </div>
            <Button variant="brand_outline" size="sm" onClick={onIndexSynthetic} loading={isUploading}>
              <Zap className="w-3.5 h-3.5" />
              Index Demo Data
            </Button>
          </div>
        </div>

        {/* Document library */}
        <div className="ent-card">
          <div className="flex items-center justify-between px-4 py-3 border-b border-[var(--border)]">
            <div className="flex items-center gap-2">
              <span className="text-[13px] font-semibold text-[var(--text-primary)]">Indexed Documents</span>
              <Badge variant="default">{documents.length}</Badge>
            </div>
            <div className="flex items-center gap-2">
              <div className="relative">
                <Search className="absolute left-2.5 top-1/2 -translate-y-1/2 w-3.5 h-3.5 text-[var(--text-muted)]" />
                <input
                  value={search}
                  onChange={e => setSearch(e.target.value)}
                  placeholder="Search documents…"
                  className="pl-8 pr-3 py-1.5 text-[12px] rounded-lg bg-[var(--bg-secondary)] border border-[var(--border)] text-[var(--text-primary)] placeholder:text-[var(--text-muted)] outline-none focus:border-emerald-400 transition-colors w-44"
                />
              </div>
              <button
                onClick={async () => {
                  setIsRefreshing(true);
                  await onRefresh();
                  setIsRefreshing(false);
                }}
                title="Refresh document list"
                className="w-7 h-7 rounded-lg flex items-center justify-center border border-[var(--border)] bg-[var(--bg-secondary)] text-[var(--text-muted)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-surface)] transition-colors"
              >
                <RefreshCw className={cn("w-3.5 h-3.5", isRefreshing && "animate-spin")} />
              </button>
            </div>
          </div>

          {filtered.length === 0 ? (
            <div className="py-12 text-center">
              <Database className="w-8 h-8 mx-auto text-[var(--text-muted)] mb-3" />
              <p className="text-[13px] text-[var(--text-muted)]">
                {documents.length === 0 ? "No documents indexed yet" : "No documents match your search"}
              </p>
            </div>
          ) : (
            <div className="divide-y divide-[var(--border)]">
              {filtered.map((doc) => {
                const Icon = getFileIcon(doc.file_name);
                const expanded = expandedId === doc.document_id;
                return (
                  <motion.div key={doc.document_id} layout className="group">
                    <div
                      className="flex items-center gap-3 px-4 py-3 hover:bg-[var(--bg-secondary)]/50 cursor-pointer transition-colors"
                      onClick={() => setExpandedId(expanded ? null : doc.document_id)}
                    >
                      <div className="w-8 h-8 rounded-lg bg-[var(--bg-secondary)] border border-[var(--border)] flex items-center justify-center flex-shrink-0">
                        <Icon className="w-4 h-4 text-[var(--text-muted)]" />
                      </div>
                      <div className="flex-1 min-w-0">
                        <div className="flex items-center gap-2">
                          <span className="text-[13px] font-medium text-[var(--text-primary)] truncate">{doc.file_name}</span>
                          {doc.is_synthetic && <Badge variant="purple">Synthetic</Badge>}
                        </div>
                        <div className="text-[11px] text-[var(--text-muted)]">
                          {formatBytes(doc.size_bytes)} · {doc.chunked_documents} chunks · {timeAgo(doc.created_at)}
                        </div>
                      </div>
                      <Badge
                        variant={doc.status === "indexed" ? "success" : doc.status === "failed" ? "danger" : "default"}
                        dot
                      >
                        {doc.status}
                      </Badge>
                      <div className="flex items-center gap-1 opacity-0 group-hover:opacity-100 transition-opacity">
                        <button
                          type="button"
                          onClick={e => { e.stopPropagation(); downloadDocument(doc.document_id); }}
                          className="w-7 h-7 rounded-lg flex items-center justify-center text-[var(--text-muted)] hover:bg-[var(--bg-secondary)] hover:text-[var(--text-primary)] transition-colors"
                        >
                          <Download className="w-3.5 h-3.5" />
                        </button>
                        <button
                          onClick={(e) => { e.stopPropagation(); onDelete(doc.document_id); }}
                          className="w-7 h-7 rounded-lg flex items-center justify-center text-[var(--text-muted)] hover:bg-red-50 dark:hover:bg-red-900/20 hover:text-red-500 transition-colors"
                        >
                          <Trash2 className="w-3.5 h-3.5" />
                        </button>
                      </div>
                      <ChevronRight className={cn("w-4 h-4 text-[var(--text-muted)] transition-transform flex-shrink-0", expanded && "rotate-90")} />
                    </div>

                    <AnimatePresence>
                      {expanded && (
                        <motion.div
                          initial={{ height: 0, opacity: 0 }}
                          animate={{ height: "auto", opacity: 1 }}
                          exit={{ height: 0, opacity: 0 }}
                          className="overflow-hidden"
                        >
                          <div className="px-4 pb-3 ml-11 grid grid-cols-3 gap-3">
                            <div className="ent-card p-3 text-center">
                              <div className="text-[15px] font-bold text-[var(--text-primary)]">{doc.parsed_documents}</div>
                              <div className="text-[10px] text-[var(--text-muted)]">Parsed docs</div>
                            </div>
                            <div className="ent-card p-3 text-center">
                              <div className="text-[15px] font-bold text-emerald-500">{doc.chunked_documents}</div>
                              <div className="text-[10px] text-[var(--text-muted)]">Chunks</div>
                            </div>
                            <div className="ent-card p-3 text-center">
                              <div className="text-[15px] font-bold text-[var(--text-primary)]">{formatBytes(doc.size_bytes)}</div>
                              <div className="text-[10px] text-[var(--text-muted)]">File size</div>
                            </div>
                          </div>
                        </motion.div>
                      )}
                    </AnimatePresence>
                  </motion.div>
                );
              })}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
