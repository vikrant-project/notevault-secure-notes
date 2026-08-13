import { useCallback, useEffect, useMemo, useState } from "react";
import { formatDistanceToNow } from "date-fns";
import { FileText, Hash, X } from "lucide-react";
import { toast } from "sonner";
import { api } from "@/lib/api";
import { useWorkspace } from "@/context/WorkspaceContext";
import { TagChip } from "@/components/workspace/TagChip";

function relTime(iso) {
  if (!iso) return "";
  try {
    return formatDistanceToNow(new Date(iso), { addSuffix: true });
  } catch {
    return "";
  }
}

export function TagSearchResults() {
  const {
    folders,
    selectedTags,
    clearTags,
    toggleTag,
    setSelectedFolderId,
    openNote,
    selectedNoteId,
  } = useWorkspace();

  const [items, setItems] = useState([]);
  const [loading, setLoading] = useState(false);
  const foldersById = useMemo(() => new Map((folders || []).map((f) => [f.id, f])), [folders]);

  const load = useCallback(async () => {
    if (selectedTags.length === 0) {
      setItems([]);
      return;
    }
    setLoading(true);
    try {
      const res = await api.search({ tags: selectedTags });
      setItems(res.items || []);
    } catch (e) {
      toast.error(e.message || "Search failed.");
      setItems([]);
    } finally {
      setLoading(false);
    }
  }, [selectedTags]);

  useEffect(() => {
    load();
  }, [load]);

  function folderBreadcrumb(folderId) {
    if (!folderId) return "Unfiled";
    const parts = [];
    let curr = foldersById.get(folderId);
    while (curr) {
      parts.unshift(curr.name);
      curr = curr.parent_id ? foldersById.get(curr.parent_id) : null;
    }
    return parts.length ? parts.join(" / ") : "Unfiled";
  }

  function goToNote(item) {
    setSelectedFolderId(item.folder_id || null);
    openNote(item.id);
  }

  return (
    <div
      className="flex w-full flex-col border-r border-slate-200 bg-white/60 md:w-[320px] md:min-w-[320px] dark:border-slate-800 dark:bg-slate-900/40"
      data-testid="tag-results"
    >
      <div className="flex flex-col gap-2 border-b border-slate-200 px-4 py-3 dark:border-slate-800">
        <div className="flex items-center justify-between gap-2">
          <div className="flex min-w-0 items-center gap-2">
            <Hash size={14} className="shrink-0 text-indigo-500" />
            <h2 className="truncate text-sm font-semibold tracking-tight text-slate-900 dark:text-slate-100">
              Tagged
            </h2>
          </div>
          <button
            type="button"
            onClick={clearTags}
            className="inline-flex h-7 items-center gap-1 rounded-md border border-slate-200 bg-white px-2 text-[11px] font-medium text-slate-600 hover:bg-slate-50 dark:border-slate-800 dark:bg-slate-900 dark:text-slate-300 dark:hover:bg-slate-800"
            data-testid="tag-results-close"
          >
            <X size={10} /> Close
          </button>
        </div>
        <div className="flex flex-wrap items-center gap-1">
          {selectedTags.map((t) => (
            <TagChip key={t} label={t} active onRemove={() => toggleTag(t, true)} />
          ))}
          <span className="ml-auto text-[10px] uppercase tracking-wider text-slate-500 dark:text-slate-400">
            {items.length} {items.length === 1 ? "match" : "matches"}
          </span>
        </div>
      </div>

      <div className="flex-1 overflow-y-auto">
        {loading ? (
          <div className="p-4 text-xs text-slate-400">Searching…</div>
        ) : items.length === 0 ? (
          <div className="flex h-full flex-col items-center justify-center px-6 text-center">
            <FileText size={22} className="text-slate-300 dark:text-slate-600" />
            <p className="mt-2 text-sm font-medium text-slate-700 dark:text-slate-200">
              No notes match {selectedTags.length === 1 ? "this tag" : "all these tags"}.
            </p>
            <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
              Try removing a tag, or add these tags to some notes.
            </p>
          </div>
        ) : (
          <ul className="divide-y divide-slate-100 dark:divide-slate-800/70">
            {items.map((n) => {
              const active = selectedNoteId === n.id;
              return (
                <li key={n.id}>
                  <button
                    type="button"
                    onClick={() => goToNote(n)}
                    className={`flex w-full flex-col gap-1 px-4 py-3 text-left transition-colors ${
                      active
                        ? "bg-indigo-50/70 dark:bg-indigo-950/40"
                        : "hover:bg-slate-50 dark:hover:bg-slate-800/60"
                    }`}
                    data-testid={`tag-result-row-${n.id}`}
                  >
                    <div className="flex items-baseline justify-between gap-2">
                      <span className="truncate text-sm font-medium text-slate-900 dark:text-slate-100">
                        {n.title || "Untitled"}
                      </span>
                      <span className="whitespace-nowrap text-[10px] text-slate-400">
                        {relTime(n.updated_at)}
                      </span>
                    </div>
                    <span className="line-clamp-2 text-xs text-slate-500 dark:text-slate-400">
                      {n.snippet || "Empty note"}
                    </span>
                    <div className="mt-1 flex flex-wrap items-center gap-1">
                      {(n.tags || []).slice(0, 4).map((t) => (
                        <TagChip key={t} label={t} size="xs" active={selectedTags.includes(t)} />
                      ))}
                      {(n.tags || []).length > 4 && (
                        <span className="text-[10px] text-slate-400">+{n.tags.length - 4}</span>
                      )}
                      <span className="ml-auto truncate text-[10px] text-slate-400">
                        {folderBreadcrumb(n.folder_id)}
                      </span>
                    </div>
                  </button>
                </li>
              );
            })}
          </ul>
        )}
      </div>
    </div>
  );
}
