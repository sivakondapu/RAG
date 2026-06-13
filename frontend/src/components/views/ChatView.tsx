import { useState, useRef, useEffect } from "react";
import { motion, AnimatePresence } from "framer-motion";
import {
  Send, Bot, User, FileText, ExternalLink, Sparkles,
  Copy, ThumbsUp, ThumbsDown, ChevronDown, Cpu, Zap,
  AlertCircle, MessageSquare, ArrowRight
} from "lucide-react";
import { Badge } from "../ui/badge";
import { Button } from "../ui/button";
import type { SourceReference } from "../../types/api";
import { cn } from "../../lib/utils";

export interface ExtendedMessage {
  role: "user" | "assistant";
  content: string;
  sources?: SourceReference[];
  retrievedChunks?: number;
  llmMode?: string;
  timestamp?: string;
  isStreaming?: boolean;
}

interface ChatViewProps {
  messages: ExtendedMessage[];
  isLoading: boolean;
  onAsk: (q: string) => void;
  documentCount: number;
  llmMode?: string;
}

const suggestions = [
  "What is the P1 incident SLA?",
  "Summarise the HR leave policy",
  "What are the data retention rules?",
  "List active procurement vendors",
];

export function ChatView({ messages, isLoading, onAsk, documentCount, llmMode }: ChatViewProps) {
  const [input, setInput] = useState("");
  const [copiedIdx, setCopiedIdx] = useState<number | null>(null);
  const bottomRef = useRef<HTMLDivElement>(null);
  const textareaRef = useRef<HTMLTextAreaElement>(null);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, isLoading]);

  const handleSend = () => {
    const q = input.trim();
    if (!q || isLoading) return;
    setInput("");
    onAsk(q);
    if (textareaRef.current) {
      textareaRef.current.style.height = "auto";
    }
  };

  const handleKey = (e: React.KeyboardEvent) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      handleSend();
    }
  };

  const handleTextareaChange = (e: React.ChangeEvent<HTMLTextAreaElement>) => {
    setInput(e.target.value);
    const ta = e.target;
    ta.style.height = "auto";
    ta.style.height = Math.min(ta.scrollHeight, 160) + "px";
  };

  const copyToClipboard = (text: string, idx: number) => {
    navigator.clipboard.writeText(text);
    setCopiedIdx(idx);
    setTimeout(() => setCopiedIdx(null), 2000);
  };

  const isEmpty = messages.length === 0;

  return (
    <div className="flex flex-col h-full">
      {/* Messages area */}
      <div className="flex-1 overflow-y-auto custom-scroll">
        {isEmpty ? (
          <EmptyChat onSuggest={onAsk} documentCount={documentCount} />
        ) : (
          <div className="max-w-3xl mx-auto px-4 py-6 space-y-6">
            <AnimatePresence initial={false}>
              {messages.map((msg, i) => (
                <motion.div
                  key={i}
                  initial={{ opacity: 0, y: 10 }}
                  animate={{ opacity: 1, y: 0 }}
                  transition={{ duration: 0.25 }}
                >
                  {msg.role === "user" ? (
                    <UserMessage msg={msg} />
                  ) : (
                    <AssistantMessage
                      msg={msg}
                      idx={i}
                      onCopy={copyToClipboard}
                      copied={copiedIdx === i}
                    />
                  )}
                </motion.div>
              ))}
            </AnimatePresence>

            {/* Loading */}
            {isLoading && (
              <motion.div initial={{ opacity: 0 }} animate={{ opacity: 1 }} className="flex gap-3">
                <div className="w-8 h-8 rounded-full bg-gradient-to-br from-emerald-500 to-teal-500 flex items-center justify-center flex-shrink-0 mt-1 shadow-md">
                  <Bot className="w-4 h-4 text-white" />
                </div>
                <div className="chat-assistant px-4 py-3 max-w-[80%]">
                  <div className="flex items-center gap-1.5">
                    <span className="text-[13px] text-[var(--text-muted)]">Reasoning</span>
                    <span className="flex gap-1">
                      {[0, 1, 2].map((d) => (
                        <span
                          key={d}
                          className="w-1.5 h-1.5 rounded-full bg-emerald-500 animate-bounce"
                          style={{ animationDelay: `${d * 0.15}s` }}
                        />
                      ))}
                    </span>
                  </div>
                </div>
              </motion.div>
            )}

            <div ref={bottomRef} />
          </div>
        )}
      </div>

      {/* Input area */}
      <div className="flex-shrink-0 px-4 pb-4 pt-2 border-t border-[var(--border)] bg-[var(--bg-surface)]">
        <div className="max-w-3xl mx-auto">
          {documentCount === 0 && (
            <div className="flex items-center gap-2 mb-2 px-3 py-2 rounded-lg bg-amber-50 dark:bg-amber-900/15 border border-amber-200 dark:border-amber-800/50">
              <AlertCircle className="w-3.5 h-3.5 text-amber-500 flex-shrink-0" />
              <span className="text-[12px] text-amber-700 dark:text-amber-400">No documents indexed. Upload docs first for grounded answers.</span>
            </div>
          )}
          <div className="flex items-end gap-2 p-2 rounded-2xl border border-[var(--border)] bg-[var(--bg-surface)] shadow-card-md focus-within:border-emerald-400 dark:focus-within:border-emerald-600 transition-colors">
            <textarea
              ref={textareaRef}
              value={input}
              onChange={handleTextareaChange}
              onKeyDown={handleKey}
              placeholder="Ask a grounded question about your indexed knowledge…"
              rows={1}
              className="flex-1 resize-none bg-transparent border-0 outline-none text-[14px] text-[var(--text-primary)] placeholder:text-[var(--text-muted)] px-2 py-1.5 max-h-40 custom-scroll"
            />
            <div className="flex items-center gap-1.5 pb-1 pr-1">
              {llmMode && (
                <div className="hidden sm:flex items-center gap-1 px-2 py-1 rounded-lg bg-[var(--bg-secondary)] border border-[var(--border)]">
                  <Cpu className="w-3 h-3 text-blue-500" />
                  <span className="text-[10px] text-[var(--text-muted)] capitalize">{llmMode}</span>
                </div>
              )}
              <motion.button
                onClick={handleSend}
                disabled={!input.trim() || isLoading}
                whileTap={{ scale: 0.93 }}
                className={cn(
                  "w-9 h-9 rounded-xl flex items-center justify-center transition-all",
                  input.trim() && !isLoading
                    ? "bg-gradient-to-r from-emerald-500 to-teal-500 text-white shadow-[0_4px_12px_rgba(16,185,129,0.35)] hover:shadow-[0_6px_16px_rgba(16,185,129,0.45)]"
                    : "bg-[var(--bg-secondary)] text-[var(--text-muted)] cursor-not-allowed"
                )}
              >
                <Send className="w-4 h-4" strokeWidth={2} />
              </motion.button>
            </div>
          </div>
          <div className="mt-1.5 text-center">
            <span className="text-[10px] text-[var(--text-muted)]">Enter to send · Shift+Enter for new line · Sources shown inline</span>
          </div>
        </div>
      </div>
    </div>
  );
}

function UserMessage({ msg }: { msg: ExtendedMessage }) {
  return (
    <div className="flex gap-3 justify-end">
      <div className="chat-user px-4 py-2.5 max-w-[78%] text-[14px] leading-relaxed whitespace-pre-wrap">
        {msg.content}
      </div>
      <div className="w-8 h-8 rounded-full bg-[var(--bg-secondary)] border border-[var(--border)] flex items-center justify-center flex-shrink-0 mt-1">
        <User className="w-4 h-4 text-[var(--text-muted)]" />
      </div>
    </div>
  );
}

function AssistantMessage({
  msg, idx, onCopy, copied
}: {
  msg: ExtendedMessage;
  idx: number;
  onCopy: (text: string, idx: number) => void;
  copied: boolean;
}) {
  const [sourcesOpen, setSourcesOpen] = useState(false);

  return (
    <div className="flex gap-3">
      <div className="w-8 h-8 rounded-full bg-gradient-to-br from-emerald-500 to-teal-500 flex items-center justify-center flex-shrink-0 mt-1 shadow-md flex-shrink-0">
        <Bot className="w-4 h-4 text-white" />
      </div>
      <div className="flex-1 max-w-[85%]">
        <div className="chat-assistant px-4 py-3">
          {/* Mode badge */}
          {msg.llmMode && (
            <div className="flex items-center gap-1.5 mb-2">
              <Sparkles className="w-3 h-3 text-emerald-500" />
              <span className="text-[10px] font-medium text-emerald-600 dark:text-emerald-400 uppercase tracking-wide">
                {msg.llmMode} · {msg.retrievedChunks ?? 0} chunks
              </span>
            </div>
          )}

          {/* Content */}
          <div className="text-[14px] leading-relaxed text-[var(--text-primary)] whitespace-pre-wrap">
            {formatMessage(msg.content)}
          </div>

          {/* Inline citations */}
          {msg.sources && msg.sources.length > 0 && (
            <div className="mt-3 pt-3 border-t border-[var(--border)]">
              <button
                onClick={() => setSourcesOpen(!sourcesOpen)}
                className="flex items-center gap-1.5 text-[12px] font-medium text-[var(--text-muted)] hover:text-[var(--text-secondary)] transition-colors"
              >
                <FileText className="w-3.5 h-3.5 text-emerald-500" />
                {msg.sources.length} source{msg.sources.length > 1 ? "s" : ""} used
                <ChevronDown className={cn("w-3.5 h-3.5 transition-transform", sourcesOpen && "rotate-180")} />
              </button>

              <AnimatePresence>
                {sourcesOpen && (
                  <motion.div
                    initial={{ height: 0, opacity: 0 }}
                    animate={{ height: "auto", opacity: 1 }}
                    exit={{ height: 0, opacity: 0 }}
                    className="overflow-hidden"
                  >
                    <div className="mt-2 space-y-2">
                      {msg.sources.map((src, si) => (
                        <div
                          key={si}
                          className="flex items-start gap-2.5 p-2.5 rounded-xl bg-[var(--bg-secondary)] border border-[var(--border)]"
                        >
                          <div className="w-5 h-5 rounded-md bg-emerald-100 dark:bg-emerald-900/30 flex items-center justify-center flex-shrink-0 mt-0.5">
                            <span className="text-[10px] font-bold text-emerald-600 dark:text-emerald-400">{si + 1}</span>
                          </div>
                          <div className="flex-1 min-w-0">
                            <div className="flex items-center gap-2 mb-0.5">
                              <span className="text-[11px] font-semibold text-[var(--text-primary)] truncate">{src.source}</span>
                              {src.page && <Badge variant="outline">p.{src.page}</Badge>}
                              <Badge variant="success" className="ml-auto">{(src.score * 100).toFixed(0)}%</Badge>
                            </div>
                            <p className="text-[11px] text-[var(--text-muted)] line-clamp-2">{src.preview}</p>
                          </div>
                        </div>
                      ))}
                    </div>
                  </motion.div>
                )}
              </AnimatePresence>
            </div>
          )}
        </div>

        {/* Actions */}
        <div className="flex items-center gap-1 mt-1.5 px-1">
          <button
            onClick={() => onCopy(msg.content, idx)}
            className="flex items-center gap-1 px-2 py-1 rounded-md text-[11px] text-[var(--text-muted)] hover:bg-[var(--bg-secondary)] transition-colors"
          >
            <Copy className="w-3 h-3" />
            {copied ? "Copied!" : "Copy"}
          </button>
          <button className="p-1 rounded-md text-[var(--text-muted)] hover:bg-[var(--bg-secondary)] transition-colors">
            <ThumbsUp className="w-3 h-3" />
          </button>
          <button className="p-1 rounded-md text-[var(--text-muted)] hover:bg-[var(--bg-secondary)] transition-colors">
            <ThumbsDown className="w-3 h-3" />
          </button>
          {msg.timestamp && (
            <span className="ml-auto text-[10px] text-[var(--text-muted)]">{msg.timestamp}</span>
          )}
        </div>
      </div>
    </div>
  );
}

function formatMessage(content: string): React.ReactNode {
  // Basic markdown-lite: bold, code blocks
  const parts = content.split(/(```[\s\S]*?```|`[^`]+`|\*\*[^*]+\*\*)/g);
  return parts.map((part, i) => {
    if (part.startsWith("```") && part.endsWith("```")) {
      const code = part.slice(3, -3).replace(/^[a-z]+\n/, "");
      return (
        <pre key={i} className="mt-2 mb-2 p-3 rounded-xl bg-[var(--bg-secondary)] border border-[var(--border)] text-[12px] font-mono overflow-x-auto text-[var(--text-primary)]">
          {code}
        </pre>
      );
    }
    if (part.startsWith("`") && part.endsWith("`")) {
      return <code key={i} className="px-1.5 py-0.5 rounded bg-[var(--bg-secondary)] text-[13px] font-mono text-emerald-600 dark:text-emerald-400">{part.slice(1, -1)}</code>;
    }
    if (part.startsWith("**") && part.endsWith("**")) {
      return <strong key={i} className="font-semibold">{part.slice(2, -2)}</strong>;
    }
    return part;
  });
}

function EmptyChat({ onSuggest, documentCount }: { onSuggest: (q: string) => void; documentCount: number }) {
  return (
    <div className="flex flex-col items-center justify-center h-full px-6 py-12">
      <motion.div
        initial={{ opacity: 0, scale: 0.9 }}
        animate={{ opacity: 1, scale: 1 }}
        className="text-center max-w-lg"
      >
        <div className="w-16 h-16 rounded-2xl bg-gradient-to-br from-emerald-500 to-teal-500 flex items-center justify-center mx-auto mb-5 shadow-[0_8px_24px_rgba(16,185,129,0.3)] animate-float">
          <Bot className="w-8 h-8 text-white" strokeWidth={1.8} />
        </div>
        <h2 className="text-[22px] font-bold text-[var(--text-primary)] mb-2">Ask your first question</h2>
        <p className="text-[14px] text-[var(--text-muted)] mb-6">
          {documentCount > 0
            ? `Get grounded AI answers from your ${documentCount} indexed document${documentCount > 1 ? "s" : ""}.`
            : "Upload documents first to get grounded answers from your knowledge base."}
        </p>

        {documentCount > 0 && (
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
            {suggestions.map((s) => (
              <motion.button
                key={s}
                onClick={() => onSuggest(s)}
                whileHover={{ scale: 1.02 }}
                whileTap={{ scale: 0.98 }}
                className="text-left px-4 py-3 rounded-xl bg-[var(--bg-surface)] border border-[var(--border)] text-[13px] text-[var(--text-secondary)] hover:border-emerald-300 dark:hover:border-emerald-700 hover:text-[var(--text-primary)] transition-all group flex items-center justify-between gap-2"
              >
                <span className="truncate">{s}</span>
                <ArrowRight className="w-3.5 h-3.5 flex-shrink-0 opacity-0 group-hover:opacity-100 text-emerald-500 transition-opacity" />
              </motion.button>
            ))}
          </div>
        )}
      </motion.div>
    </div>
  );
}
