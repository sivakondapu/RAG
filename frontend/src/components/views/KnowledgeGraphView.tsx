import { useState } from "react";
import { motion } from "framer-motion";
import { Network, Search, ZoomIn, ZoomOut, Maximize2, Info, ChevronRight } from "lucide-react";
import { Badge } from "../ui/badge";
import { cn } from "../../lib/utils";

interface GraphNode {
  id: string;
  label: string;
  type: "document" | "department" | "policy" | "employee" | "concept";
  x: number;
  y: number;
  connections: string[];
  color: string;
  size: number;
}

interface GraphEdge {
  from: string;
  to: string;
  label: string;
}

const NODE_COLORS = {
  document: "#10b981",
  department: "#3b82f6",
  policy: "#f59e0b",
  employee: "#8b5cf6",
  concept: "#14b8a6",
};

const NODE_LABELS: Record<string, string> = {
  document: "Document",
  department: "Department",
  policy: "Policy",
  employee: "Employee",
  concept: "Concept",
};

const graphNodes: GraphNode[] = [
  { id: "hr_dept", label: "HR Dept", type: "department", x: 300, y: 120, connections: ["leave_policy", "onboarding_doc", "payroll_policy"], color: NODE_COLORS.department, size: 18 },
  { id: "finance_dept", label: "Finance Dept", type: "department", x: 520, y: 200, connections: ["expense_policy", "budget_doc"], color: NODE_COLORS.department, size: 18 },
  { id: "legal_dept", label: "Legal Dept", type: "department", x: 160, y: 260, connections: ["compliance_doc", "contract_policy"], color: NODE_COLORS.department, size: 16 },
  { id: "it_dept", label: "IT Dept", type: "department", x: 420, y: 320, connections: ["security_policy", "it_handbook"], color: NODE_COLORS.department, size: 16 },
  { id: "leave_policy", label: "Leave Policy", type: "policy", x: 200, y: 100, connections: ["hr_dept", "compliance_doc"], color: NODE_COLORS.policy, size: 14 },
  { id: "expense_policy", label: "Expense Policy", type: "policy", x: 600, y: 140, connections: ["finance_dept"], color: NODE_COLORS.policy, size: 14 },
  { id: "security_policy", label: "Security Policy", type: "policy", x: 500, y: 380, connections: ["it_dept", "compliance_doc"], color: NODE_COLORS.policy, size: 14 },
  { id: "contract_policy", label: "Contract Policy", type: "policy", x: 80, y: 180, connections: ["legal_dept"], color: NODE_COLORS.policy, size: 13 },
  { id: "onboarding_doc", label: "Onboarding Guide", type: "document", x: 340, y: 60, connections: ["hr_dept"], color: NODE_COLORS.document, size: 13 },
  { id: "budget_doc", label: "Budget Report", type: "document", x: 640, y: 260, connections: ["finance_dept"], color: NODE_COLORS.document, size: 13 },
  { id: "compliance_doc", label: "Compliance Framework", type: "document", x: 200, y: 340, connections: ["legal_dept", "leave_policy", "security_policy"], color: NODE_COLORS.document, size: 15 },
  { id: "it_handbook", label: "IT Handbook", type: "document", x: 540, y: 400, connections: ["it_dept"], color: NODE_COLORS.document, size: 12 },
  { id: "payroll_policy", label: "Payroll Policy", type: "policy", x: 380, y: 160, connections: ["hr_dept", "finance_dept"], color: NODE_COLORS.policy, size: 13 },
  { id: "remote_work", label: "Remote Work", type: "concept", x: 120, y: 390, connections: ["leave_policy", "it_handbook"], color: NODE_COLORS.concept, size: 12 },
  { id: "data_privacy", label: "Data Privacy", type: "concept", x: 420, y: 440, connections: ["compliance_doc", "security_policy"], color: NODE_COLORS.concept, size: 12 },
];

const graphEdges: GraphEdge[] = [
  { from: "hr_dept", to: "leave_policy", label: "governs" },
  { from: "hr_dept", to: "onboarding_doc", label: "owns" },
  { from: "hr_dept", to: "payroll_policy", label: "governs" },
  { from: "finance_dept", to: "expense_policy", label: "owns" },
  { from: "finance_dept", to: "budget_doc", label: "owns" },
  { from: "finance_dept", to: "payroll_policy", label: "approves" },
  { from: "legal_dept", to: "compliance_doc", label: "owns" },
  { from: "legal_dept", to: "contract_policy", label: "governs" },
  { from: "it_dept", to: "security_policy", label: "governs" },
  { from: "it_dept", to: "it_handbook", label: "owns" },
  { from: "leave_policy", to: "compliance_doc", label: "references" },
  { from: "security_policy", to: "compliance_doc", label: "references" },
  { from: "remote_work", to: "leave_policy", label: "covered by" },
  { from: "remote_work", to: "it_handbook", label: "covered by" },
  { from: "data_privacy", to: "compliance_doc", label: "defined in" },
  { from: "data_privacy", to: "security_policy", label: "enforced by" },
];

function getNodeById(id: string) {
  return graphNodes.find(n => n.id === id);
}

const entityCounts = Object.entries(
  graphNodes.reduce((acc, n) => {
    acc[n.type] = (acc[n.type] || 0) + 1;
    return acc;
  }, {} as Record<string, number>)
);

export function KnowledgeGraphView() {
  const [selected, setSelected] = useState<string | null>(null);
  const [hoveredEdge, setHoveredEdge] = useState<string | null>(null);
  const [searchTerm, setSearchTerm] = useState("");

  const selectedNode = graphNodes.find(n => n.id === selected);
  const connectedIds = selectedNode?.connections ?? [];

  const filteredNodes = searchTerm
    ? graphNodes.filter(n => n.label.toLowerCase().includes(searchTerm.toLowerCase()))
    : graphNodes;

  const visibleIds = new Set(filteredNodes.map(n => n.id));

  return (
    <div className="flex flex-col h-full">
      {/* Header */}
      <div className="px-6 py-4 border-b border-[var(--border)] bg-[var(--bg-surface)] flex items-center justify-between gap-4 flex-shrink-0">
        <div>
          <h2 className="text-[15px] font-bold text-[var(--text-primary)]">Knowledge Graph</h2>
          <p className="text-[11px] text-[var(--text-muted)]">{graphNodes.length} entities · {graphEdges.length} relationships</p>
        </div>
        <div className="flex items-center gap-2">
          <div className="relative">
            <Search className="absolute left-2.5 top-1/2 -translate-y-1/2 w-3.5 h-3.5 text-[var(--text-muted)]" />
            <input
              value={searchTerm}
              onChange={e => setSearchTerm(e.target.value)}
              placeholder="Search entities…"
              className="pl-8 pr-3 py-1.5 text-[12px] rounded-lg bg-[var(--bg-secondary)] border border-[var(--border)] text-[var(--text-primary)] placeholder:text-[var(--text-muted)] outline-none focus:border-emerald-400 transition-colors w-40"
            />
          </div>
          {selected && (
            <button
              onClick={() => setSelected(null)}
              className="text-[12px] text-[var(--text-muted)] hover:text-[var(--text-primary)] px-2 py-1.5 rounded-lg hover:bg-[var(--bg-secondary)] transition-colors"
            >
              Clear selection
            </button>
          )}
        </div>
      </div>

      <div className="flex flex-1 overflow-hidden">
        {/* Graph canvas */}
        <div className="flex-1 relative overflow-hidden bg-[var(--bg-primary)] bg-mesh">
          {/* Legend */}
          <div className="absolute top-4 left-4 z-10 ent-card px-3 py-2">
            <div className="text-[10px] font-semibold text-[var(--text-muted)] mb-1.5 uppercase tracking-wide">Entity Types</div>
            <div className="space-y-1">
              {entityCounts.map(([type, count]) => (
                <div key={type} className="flex items-center gap-2">
                  <div className="w-2.5 h-2.5 rounded-full" style={{ background: NODE_COLORS[type as keyof typeof NODE_COLORS] }} />
                  <span className="text-[11px] text-[var(--text-secondary)] capitalize">{NODE_LABELS[type]}</span>
                  <span className="text-[10px] text-[var(--text-muted)] ml-auto pl-2">{count}</span>
                </div>
              ))}
            </div>
          </div>

          <svg
            width="100%"
            height="100%"
            viewBox="0 0 720 500"
            className="w-full h-full"
            onClick={() => setSelected(null)}
          >
            {/* Defs */}
            <defs>
              <marker id="arrow" markerWidth="8" markerHeight="8" refX="6" refY="3" orient="auto">
                <path d="M0,0 L0,6 L8,3 z" fill="var(--text-muted)" opacity="0.4" />
              </marker>
              {Object.entries(NODE_COLORS).map(([type, color]) => (
                <radialGradient key={type} id={`grad-${type}`} cx="35%" cy="35%" r="65%">
                  <stop offset="0%" stopColor={color} stopOpacity="0.9" />
                  <stop offset="100%" stopColor={color} stopOpacity="0.6" />
                </radialGradient>
              ))}
            </defs>

            {/* Edges */}
            {graphEdges.map((edge, i) => {
              const from = getNodeById(edge.from);
              const to = getNodeById(edge.to);
              if (!from || !to) return null;
              if (!visibleIds.has(edge.from) || !visibleIds.has(edge.to)) return null;

              const isHighlighted = selected
                ? (edge.from === selected || edge.to === selected)
                : true;

              const mx = (from.x + to.x) / 2;
              const my = (from.y + to.y) / 2;

              return (
                <g key={i}>
                  <line
                    x1={from.x} y1={from.y} x2={to.x} y2={to.y}
                    stroke={isHighlighted && selected ? "#10b981" : "var(--border)"}
                    strokeWidth={isHighlighted && selected ? 1.5 : 1}
                    strokeOpacity={isHighlighted ? (selected ? 0.8 : 0.5) : 0.1}
                    markerEnd="url(#arrow)"
                    strokeDasharray={isHighlighted && !selected ? "none" : "none"}
                  />
                  {selected && isHighlighted && (
                    <text x={mx} y={my - 4} textAnchor="middle" className="text-[8px]" fill="var(--text-muted)" fontSize={8}>
                      {edge.label}
                    </text>
                  )}
                </g>
              );
            })}

            {/* Nodes */}
            {graphNodes.map((node) => {
              if (!visibleIds.has(node.id)) return null;
              const isSelected = selected === node.id;
              const isConnected = connectedIds.includes(node.id);
              const dimmed = selected && !isSelected && !isConnected;

              return (
                <motion.g
                  key={node.id}
                  onClick={(e) => { e.stopPropagation(); setSelected(isSelected ? null : node.id); }}
                  className="cursor-pointer"
                  animate={{ opacity: dimmed ? 0.25 : 1 }}
                  transition={{ duration: 0.2 }}
                >
                  {/* Glow ring */}
                  {(isSelected || isConnected) && (
                    <motion.circle
                      cx={node.x} cy={node.y} r={node.size + 6}
                      fill="none"
                      stroke={isSelected ? node.color : "#10b981"}
                      strokeWidth={1.5}
                      opacity={0.4}
                      animate={{ r: [node.size + 4, node.size + 8, node.size + 4] }}
                      transition={{ repeat: Infinity, duration: 2, ease: "easeInOut" }}
                    />
                  )}

                  <circle
                    cx={node.x} cy={node.y} r={node.size}
                    fill={`url(#grad-${node.type})`}
                    stroke={isSelected ? node.color : "rgba(255,255,255,0.3)"}
                    strokeWidth={isSelected ? 2 : 1}
                  />
                  <text
                    x={node.x} y={node.y + node.size + 12}
                    textAnchor="middle"
                    fill={isSelected ? node.color : "var(--text-secondary)"}
                    fontSize={10}
                    fontWeight={isSelected ? "700" : "500"}
                    className="select-none"
                  >
                    {node.label}
                  </text>
                </motion.g>
              );
            })}
          </svg>
        </div>

        {/* Side panel */}
        {selectedNode && (
          <motion.div
            initial={{ width: 0, opacity: 0 }}
            animate={{ width: 240, opacity: 1 }}
            exit={{ width: 0, opacity: 0 }}
            className="flex-shrink-0 border-l border-[var(--border)] bg-[var(--bg-surface)] overflow-y-auto custom-scroll"
          >
            <div className="p-4">
              <div className="flex items-center gap-2 mb-3">
                <div className="w-3 h-3 rounded-full" style={{ background: selectedNode.color }} />
                <span className="text-[13px] font-bold text-[var(--text-primary)]">{selectedNode.label}</span>
              </div>
              <Badge variant="outline" className="mb-4 capitalize">{NODE_LABELS[selectedNode.type]}</Badge>

              <div className="text-[11px] font-semibold text-[var(--text-muted)] uppercase tracking-wide mb-2">
                Connections ({connectedIds.length})
              </div>
              <div className="space-y-1.5">
                {connectedIds.map((cid) => {
                  const connected = getNodeById(cid);
                  if (!connected) return null;
                  const edge = graphEdges.find(e =>
                    (e.from === selectedNode.id && e.to === cid) ||
                    (e.to === selectedNode.id && e.from === cid)
                  );
                  return (
                    <button
                      key={cid}
                      onClick={() => setSelected(cid)}
                      className="w-full flex items-center gap-2 p-2 rounded-lg hover:bg-[var(--bg-secondary)] transition-colors text-left"
                    >
                      <div className="w-2 h-2 rounded-full flex-shrink-0" style={{ background: connected.color }} />
                      <div className="flex-1 min-w-0">
                        <div className="text-[11px] font-medium text-[var(--text-primary)] truncate">{connected.label}</div>
                        {edge && <div className="text-[10px] text-[var(--text-muted)]">{edge.label}</div>}
                      </div>
                      <ChevronRight className="w-3 h-3 text-[var(--text-muted)]" />
                    </button>
                  );
                })}
              </div>
            </div>
          </motion.div>
        )}
      </div>
    </div>
  );
}
