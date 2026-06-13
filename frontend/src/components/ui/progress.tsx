import { cn } from "../../lib/utils";

interface ProgressProps {
  value: number;
  className?: string;
  color?: "green" | "blue" | "amber" | "purple";
  size?: "sm" | "md" | "lg";
  animated?: boolean;
}

const colors = {
  green: "from-emerald-500 to-teal-500",
  blue: "from-blue-500 to-indigo-500",
  amber: "from-amber-500 to-orange-500",
  purple: "from-violet-500 to-indigo-500",
};

const heights = { sm: "h-1", md: "h-1.5", lg: "h-2.5" };

export function Progress({ value, className, color = "green", size = "md", animated }: ProgressProps) {
  const safe = Math.max(0, Math.min(100, value));
  return (
    <div className={cn("w-full overflow-hidden rounded-full bg-[var(--bg-tertiary)]", heights[size], className)}>
      <div
        className={cn(
          "h-full rounded-full bg-gradient-to-r transition-all duration-500 ease-out",
          colors[color],
          animated && "relative overflow-hidden"
        )}
        style={{ width: `${safe}%` }}
      >
        {animated && (
          <div className="absolute inset-0 bg-gradient-to-r from-transparent via-white/20 to-transparent animate-shimmer" />
        )}
      </div>
    </div>
  );
}
