import { X } from "lucide-react";

/**
 * Small, consistent tag chip used across editor, note-list, sidebar, search palette.
 * Tone:
 *   default → neutral fill, subtle
 *   active  → indigo fill, indicating selection or hover intent
 */
export function TagChip({
  label,
  onRemove,
  onClick,
  active = false,
  size = "sm",
  className = "",
  interactive = false,
}) {
  const sizeClass =
    size === "xs"
      ? "h-5 px-2 text-[10px]"
      : "h-6 px-2.5 text-[11px]";
  const toneClass = active
    ? "bg-indigo-100 text-indigo-800 hover:bg-indigo-200 dark:bg-indigo-950/70 dark:text-indigo-100"
    : "bg-slate-100 text-slate-700 hover:bg-slate-200 dark:bg-slate-800 dark:text-slate-200 dark:hover:bg-slate-700";
  const cursor = interactive || onClick ? "cursor-pointer" : "";
  return (
    <span
      onClick={onClick}
      className={`inline-flex items-center gap-1 rounded-full font-medium transition-colors ${sizeClass} ${toneClass} ${cursor} ${className}`}
      data-testid={`tag-chip-${label}`}
    >
      <span className="truncate">{label}</span>
      {onRemove ? (
        <button
          type="button"
          onClick={(e) => {
            e.stopPropagation();
            onRemove(label);
          }}
          className="ml-0.5 -mr-1 flex h-3.5 w-3.5 items-center justify-center rounded-full text-slate-500 hover:bg-slate-300/70 hover:text-slate-900 dark:hover:bg-slate-700"
          aria-label={`Remove ${label}`}
          data-testid={`tag-chip-remove-${label}`}
        >
          <X size={10} />
        </button>
      ) : null}
    </span>
  );
}
