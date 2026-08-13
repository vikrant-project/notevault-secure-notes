import { ChevronDown, ChevronRight, Hash, Tag as TagIcon } from "lucide-react";
import { useState } from "react";
import { useWorkspace } from "@/context/WorkspaceContext";

export function TagList() {
  const { tags, selectedTags, toggleTag, clearTags } = useWorkspace();
  const [open, setOpen] = useState(true);

  return (
    <div className="mt-2 border-t border-slate-200 px-3 pt-3 dark:border-slate-800" data-testid="tag-list">
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        className="mb-1 flex w-full items-center justify-between px-1.5 text-xs font-semibold uppercase tracking-wider text-slate-500 hover:text-slate-700 dark:text-slate-400 dark:hover:text-slate-200"
        data-testid="tag-list-toggle"
      >
        <span className="flex items-center gap-1.5">
          {open ? <ChevronDown size={12} /> : <ChevronRight size={12} />}
          Tags
        </span>
        <span className="rounded-full bg-slate-100 px-1.5 py-0.5 text-[10px] font-medium text-slate-500 dark:bg-slate-800 dark:text-slate-400">
          {tags.length}
        </span>
      </button>

      {open && (
        <div className="space-y-0.5">
          {tags.length === 0 ? (
            <p className="px-1.5 py-2 text-[11px] leading-relaxed text-slate-500 dark:text-slate-400">
              No tags yet. Add tags to a note to see them here.
            </p>
          ) : (
            <>
              {selectedTags.length > 0 && (
                <button
                  type="button"
                  onClick={clearTags}
                  className="mb-1 w-full rounded-md px-2 py-1 text-left text-[11px] font-medium text-indigo-600 hover:bg-indigo-50 dark:text-indigo-300 dark:hover:bg-indigo-950/60"
                  data-testid="tag-list-clear"
                >
                  Clear selection ({selectedTags.length})
                </button>
              )}
              {tags.map((t) => {
                const active = selectedTags.includes(t.name);
                return (
                  <button
                    type="button"
                    key={t.name}
                    onClick={(e) => toggleTag(t.name, e.metaKey || e.ctrlKey || e.shiftKey)}
                    className={`flex w-full items-center gap-2 rounded-md px-2 py-1 text-sm transition-colors ${
                      active
                        ? "bg-indigo-50 text-indigo-900 dark:bg-indigo-950/60 dark:text-indigo-100"
                        : "text-slate-700 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800/70"
                    }`}
                    data-testid={`tag-item-${t.name}`}
                  >
                    <Hash
                      size={12}
                      className={active ? "text-indigo-500" : "text-slate-400"}
                    />
                    <span className="min-w-0 flex-1 truncate text-left">{t.name}</span>
                    <span className="tabular-nums text-[10px] font-medium text-slate-400">
                      {t.count}
                    </span>
                  </button>
                );
              })}
            </>
          )}
          <p className="mt-2 flex items-center gap-1 px-1.5 pt-1 text-[10px] leading-relaxed text-slate-400 dark:text-slate-500">
            <TagIcon size={10} />
            Cmd/Ctrl-click to combine tags (AND)
          </p>
        </div>
      )}
    </div>
  );
}
