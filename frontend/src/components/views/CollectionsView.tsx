import { useEffect, useState } from "react";
import { motion } from "framer-motion";
import { Plus, Database, FileText, MoreHorizontal, RefreshCw, AlertCircle } from "lucide-react";
import { Badge } from "../ui/badge";
import { Button } from "../ui/button";
import { getCollections } from "../../api/client";
import type { CollectionStats } from "../../types/api";

export function CollectionsView() {
  const [collections, setCollections] = useState<CollectionStats[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const fetchCollections = async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await getCollections();
      setCollections(res.collections);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load collections");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    fetchCollections();
  }, []);

  return (
    <div className="flex-1 overflow-y-auto custom-scroll">
      <div className="max-w-4xl mx-auto px-6 py-6 space-y-5">
        <div className="flex items-center justify-between">
          <div>
            <h2 className="text-[18px] font-bold text-[var(--text-primary)]">Collections</h2>
            <p className="text-[13px] text-[var(--text-muted)] mt-0.5">Organised knowledge spaces per department</p>
          </div>
          <div className="flex items-center gap-2">
            <Button size="sm" variant="ghost" onClick={fetchCollections} disabled={loading} title="Refresh">
              <RefreshCw className={`w-3.5 h-3.5 ${loading ? "animate-spin" : ""}`} />
            </Button>
            <Button size="sm">
              <Plus className="w-3.5 h-3.5" />
              New Collection
            </Button>
          </div>
        </div>

        {error && (
          <div className="flex items-center gap-2 p-3 rounded-xl bg-red-50 dark:bg-red-900/20 text-red-600 dark:text-red-400 text-[13px]">
            <AlertCircle className="w-4 h-4 shrink-0" />
            <span>{error}</span>
          </div>
        )}

        {loading && collections.length === 0 ? (
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
            {Array.from({ length: 6 }).map((_, i) => (
              <div key={i} className="ent-card p-4 animate-pulse">
                <div className="flex items-start gap-3 mb-3">
                  <div className="w-10 h-10 rounded-xl bg-[var(--bg-secondary)]" />
                  <div className="flex-1 space-y-2">
                    <div className="h-3 w-32 bg-[var(--bg-secondary)] rounded" />
                    <div className="h-2 w-48 bg-[var(--bg-secondary)] rounded" />
                  </div>
                </div>
                <div className="flex gap-4">
                  <div className="h-2 w-16 bg-[var(--bg-secondary)] rounded" />
                  <div className="h-2 w-20 bg-[var(--bg-secondary)] rounded" />
                </div>
              </div>
            ))}
          </div>
        ) : (
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
            {collections.map((col, i) => (
              <motion.div
                key={col.id}
                initial={{ opacity: 0, y: 8 }}
                animate={{ opacity: 1, y: 0 }}
                transition={{ delay: i * 0.07 }}
                className="ent-card p-4 cursor-pointer hover:-translate-y-0.5 transition-transform"
              >
                <div className="flex items-start justify-between mb-3">
                  <div className="flex items-center gap-3">
                    <div className={`w-10 h-10 rounded-xl bg-gradient-to-br ${col.color} flex items-center justify-center text-lg shadow-md`}>
                      {col.emoji}
                    </div>
                    <div>
                      <div className="text-[13px] font-semibold text-[var(--text-primary)]">{col.name}</div>
                      <div className="text-[11px] text-[var(--text-muted)]">{col.desc}</div>
                    </div>
                  </div>
                  <button className="w-7 h-7 rounded-lg flex items-center justify-center text-[var(--text-muted)] hover:bg-[var(--bg-secondary)] transition-colors">
                    <MoreHorizontal className="w-4 h-4" />
                  </button>
                </div>
                <div className="flex items-center gap-4 text-[12px]">
                  <div className="flex items-center gap-1.5 text-[var(--text-muted)]">
                    <FileText className="w-3.5 h-3.5" />
                    <span>{col.docs} docs</span>
                  </div>
                  <div className="flex items-center gap-1.5 text-[var(--text-muted)]">
                    <Database className="w-3.5 h-3.5" />
                    <span>{col.chunks.toLocaleString()} chunks</span>
                  </div>
                  <Badge variant={col.chunks > 0 ? "success" : "default"} className="ml-auto">
                    {col.chunks > 0 ? "Active" : "Empty"}
                  </Badge>
                </div>
              </motion.div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
