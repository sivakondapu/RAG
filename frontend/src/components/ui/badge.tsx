import * as React from "react";
import { cn } from "../../lib/utils";

type BadgeVariant = "default" | "success" | "warning" | "danger" | "info" | "purple" | "outline";

interface BadgeProps extends React.HTMLAttributes<HTMLSpanElement> {
  variant?: BadgeVariant;
  dot?: boolean;
}

const styles: Record<BadgeVariant, string> = {
  default: "bg-slate-100 text-slate-600 dark:bg-slate-800/80 dark:text-slate-300",
  success: "bg-emerald-50 text-emerald-700 border border-emerald-200/80 dark:bg-emerald-900/20 dark:text-emerald-400 dark:border-emerald-800/50",
  warning: "bg-amber-50 text-amber-700 border border-amber-200/80 dark:bg-amber-900/20 dark:text-amber-400 dark:border-amber-800/50",
  danger: "bg-red-50 text-red-700 border border-red-200/80 dark:bg-red-900/20 dark:text-red-400 dark:border-red-800/50",
  info: "bg-blue-50 text-blue-700 border border-blue-200/80 dark:bg-blue-900/20 dark:text-blue-400 dark:border-blue-800/50",
  purple: "bg-violet-50 text-violet-700 border border-violet-200/80 dark:bg-violet-900/20 dark:text-violet-400 dark:border-violet-800/50",
  outline: "bg-transparent border border-slate-200 text-slate-500 dark:border-slate-700 dark:text-slate-400",
};

const dotColors: Record<BadgeVariant, string> = {
  default: "bg-slate-400",
  success: "bg-emerald-500",
  warning: "bg-amber-500",
  danger: "bg-red-500",
  info: "bg-blue-500",
  purple: "bg-violet-500",
  outline: "bg-slate-400",
};

export function Badge({ variant = "default", children, className, dot, ...props }: BadgeProps) {
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1.5 px-2 py-0.5 rounded-full text-[11px] font-medium tracking-wide",
        styles[variant],
        className
      )}
      {...props}
    >
      {dot && <span className={cn("w-1.5 h-1.5 rounded-full flex-shrink-0", dotColors[variant])} />}
      {children}
    </span>
  );
}
