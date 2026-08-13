import { NotebookPen } from "lucide-react";

export function Wordmark({
  size = "md",
  showBadge = false,
  tone = "dark",
  className = "",
}) {
  const sizes = {
    sm: { text: "text-base", badge: "p-1 rounded-md", icon: 14 },
    md: { text: "text-lg", badge: "p-1.5 rounded-lg", icon: 16 },
    lg: { text: "text-2xl", badge: "p-2 rounded-xl", icon: 20 },
  };
  const s = sizes[size] || sizes.md;
  const textColor =
    tone === "light"
      ? "text-white"
      : "text-slate-900 dark:text-slate-50";
  return (
    <div
      className={`flex items-center gap-2 ${className}`}
      data-testid="brand-wordmark"
    >
      <span
        className={`${s.badge} inline-flex items-center justify-center bg-indigo-600 text-white shadow-sm shadow-indigo-500/30`}
        aria-hidden="true"
      >
        <NotebookPen size={s.icon} strokeWidth={2.25} />
      </span>
      <span
        className={`${s.text} ${textColor} font-extrabold tracking-wordmark`}
      >
        NoteVault
      </span>
      {showBadge && (
        <span className="ml-1 rounded-full border border-indigo-200 bg-indigo-50 px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wider text-indigo-700 dark:border-indigo-900 dark:bg-indigo-950/60 dark:text-indigo-300">
          Phase 1
        </span>
      )}
    </div>
  );
}
