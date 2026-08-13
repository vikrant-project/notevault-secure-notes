import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { formatDistanceToNow } from "date-fns";
import { CornerDownLeft, FileText, Hash, Search, X } from "lucide-react";
import { Dialog, DialogContent, DialogTitle, DialogDescription } from "@/components/ui/dialog";
import { VisuallyHidden } from "@radix-ui/react-visually-hidden";
import { api } from "@/lib/api";
import { useWorkspace } from "@/context/WorkspaceContext";
import { TagChip } from "@/components/workspace/TagChip";

const DEBOUNCE_MS = 200;

function relTime(iso) {
  if (!iso) return "";
  try {
    return formatDistanceToNow(new Date(iso), { addSuffix: true });
  } catch {
    return "";
  }
}

/**
 * Highlight substring matches by splitting into safe React nodes (no innerHTML).
 * Splits on the query terms (case-insensitive), preserving original casing.
 */
function highlight(text, query) {
  if (!text || !query) return text;
  const terms = query
    .split(/\s+/)
    .filter((t) => t.length >= 2)
    .map((t) => t.toLowerCase());
  if (!terms.length) return text;
  const pattern = terms
    .sort((a, b) => b.length - a.length)
    .map((t) => t.replace(/[-/\\^$*+?.()|[\]{}]/g, "\\$&"))
    .join("|");
  const re = new RegExp(`(${pattern})`, "ig");
  const parts = text.split(re);
  return parts.map((p, i) =>
    re.test(p) ? (
      <mark
        key={i}
        className="rounded bg-amber-200/70 px-0.5 text-slate-900 dark:bg-amber-500/40 dark:text-white"
      >
        {p}
      </mark>
    ) : (
      <span key={i}>{p}</span>
    )
  );
}

export function SearchPalette({ open, onClose }) {
  const {
    folders,
    tags,
    setSelectedFolderId,
    openNote,
    recentNotes,
    reloadRecents,
  } = useWorkspace();

  const [q, setQ] = useState("");
  const [selTags, setSelTags] = useState([]);
  const [items, setItems] = useState([]);
  const [loading, setLoading] = useState(false);
  const [cursor, setCursor] = useState(0);
  const inputRef = useRef(null);
  const timerRef = useRef(null);
  const foldersById = useMemo(() => new Map((folders || []).map((f) => [f.id, f])), [folders]);

  const reset = useCallback(() => {
    setQ("");
    setSelTags([]);
    setItems([]);
    setCursor(0);
  }, []);

  useEffect(() => {
    if (open) {
      reloadRecents?.();
      setTimeout(() => inputRef.current?.focus(), 50);
    } else {
      reset();
    }
  }, [open, reset, reloadRecents]);

  // Debounced search
  const runSearch = useCallback(async (nextQ, nextTags) => {
    const query = nextQ.trim();
    if (!query && nextTags.length === 0) {
      setItems([]);
      setLoading(false);
      return;
    }
    setLoading(true);
    try {
      const res = await api.search({ q: query || undefined, tags: nextTags });
      setItems(res.items || []);
      setCursor(0);
    } catch (e) {
      setItems([]);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    if (!open) return;
    if (timerRef.current) clearTimeout(timerRef.current);
    timerRef.current = setTimeout(() => {
      runSearch(q, selTags);
    }, DEBOUNCE_MS);
    return () => {
      if (timerRef.current) clearTimeout(timerRef.current);
    };
  }, [q, selTags, open, runSearch]);

  const empty = q.trim() === "" && selTags.length === 0;
  const display = empty ? recentNotes || [] : items;

  function folderBreadcrumb(folderId) {
    if (!folderId) return "Unfiled";
    const parts = [];
    let curr = foldersById.get(folderId);
    while (curr) {
      parts.unshift(curr.name);
      curr = curr.parent_id ? foldersById.get(curr.parent_id) : null;
    }
    return parts.join(" / ") || "Unfiled";
  }

  function open_note(item) {
    setSelectedFolderId(item.folder_id || null);
    openNote(item.id);
    onClose();
  }

  function onKeyDown(e) {
    if (e.key === "ArrowDown") {
      e.preventDefault();
      setCursor((c) => Math.min(c + 1, Math.max(0, display.length - 1)));
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      setCursor((c) => Math.max(0, c - 1));
    } else if (e.key === "Enter") {
      e.preventDefault();
      const item = display[cursor];
      if (item) open_note(item);
    } else if (e.key === "Escape") {
      e.preventDefault();
      onClose();
    }
  }

  function toggleTag(name) {
    setSelTags((prev) =>
      prev.includes(name) ? prev.filter((x) => x !== name) : [...prev, name]
    );
  }

  const tagSuggestions = useMemo(() => {
    if (!q.trim()) return tags.slice(0, 8);
    const prefix = q.trim().toLowerCase();
    return tags.filter((t) => t.name.includes(prefix)).slice(0, 8);
  }, [q, tags]);

  return (
    <Dialog open={open} onOpenChange={(v) => (!v ? onClose() : null)}>
      <DialogContent
        className="max-w-2xl gap-0 overflow-hidden p-0"
        data-testid="search-palette"
      >
        <VisuallyHidden>
          <DialogTitle>Search notes</DialogTitle>
          <DialogDescription>
            Search notes by title, body, or tags. Use tag chips to filter.
          </DialogDescription>
        </VisuallyHidden>
        <div className="flex items-center gap-3 border-b border-slate-200 px-4 py-3 dark:border-slate-800">
          <Search size={16} className="shrink-0 text-slate-400" />
          <input
            ref={inputRef}
            value={q}
            onChange={(e) => setQ(e.target.value)}
            onKeyDown={onKeyDown}
            placeholder="Search notes by title, body, or tags…"
            className="flex-1 bg-transparent text-sm text-slate-900 placeholder:text-slate-400 focus:outline-none dark:text-slate-100"
            data-testid="search-palette-input"
          />
          {(q || selTags.length > 0) && (
            <button
              type="button"
              onClick={() => reset()}
              className="rounded p-1 text-slate-400 hover:bg-slate-100 hover:text-slate-700 dark:hover:bg-slate-800"
              aria-label="Clear"
              data-testid="search-palette-clear"
            >
              <X size={14} />
            </button>
          )}
        </div>

        {(tagSuggestions.length > 0 || selTags.length > 0) && (
          <div className="flex flex-wrap items-center gap-1 border-b border-slate-200 px-4 py-2 dark:border-slate-800">
            {selTags.map((t) => (
              <TagChip key={t} label={t} active onRemove={() => toggleTag(t)} />
            ))}
            {tagSuggestions
              .filter((t) => !selTags.includes(t.name))
              .map((t) => (
                <TagChip
                  key={t.name}
                  label={t.name}
                  onClick={() => toggleTag(t.name)}
                  interactive
                />
              ))}
          </div>
        )}

        <div
          className="max-h-[400px] overflow-y-auto"
          data-testid="search-palette-results"
          onKeyDown={onKeyDown}
        >
          {loading ? (
            <div className="p-4 text-xs text-slate-400">Searching…</div>
          ) : display.length === 0 ? (
            <div className="p-8 text-center">
              <FileText size={20} className="mx-auto text-slate-300 dark:text-slate-600" />
              <p className="mt-2 text-sm text-slate-500 dark:text-slate-400">
                {empty ? "No recent notes." : "No matches. Try a different query."}
              </p>
            </div>
          ) : (
            <>
              {empty && (
                <p className="px-4 pt-3 text-[10px] font-semibold uppercase tracking-wider text-slate-400">
                  Recent
                </p>
              )}
              <ul className="p-2">
                {display.map((item, i) => (
                  <li key={item.id}>
                    <button
                      type="button"
                      onMouseEnter={() => setCursor(i)}
                      onClick={() => open_note(item)}
                      className={`flex w-full flex-col gap-1 rounded-lg px-3 py-2 text-left transition-colors ${
                        cursor === i
                          ? "bg-indigo-50 dark:bg-indigo-950/40"
                          : "hover:bg-slate-50 dark:hover:bg-slate-800/60"
                      }`}
                      data-testid={`search-result-row-${item.id}`}
                    >
                      <div className="flex items-baseline justify-between gap-2">
                        <span className="truncate text-sm font-medium text-slate-900 dark:text-slate-100">
                          {highlight(item.title || "Untitled", q)}
                        </span>
                        <span className="whitespace-nowrap text-[10px] text-slate-400">
                          {relTime(item.updated_at)}
                        </span>
                      </div>
                      <span className="line-clamp-1 text-xs text-slate-500 dark:text-slate-400">
                        {highlight(item.snippet || "", q)}
                      </span>
                      <div className="flex flex-wrap items-center gap-1 pt-0.5">
                        {(item.tags || []).slice(0, 4).map((t) => (
                          <TagChip
                            key={t}
                            label={t}
                            size="xs"
                            active={selTags.includes(t)}
                          />
                        ))}
                        <span className="ml-auto truncate text-[10px] text-slate-400">
                          {folderBreadcrumb(item.folder_id)}
                        </span>
                      </div>
                    </button>
                  </li>
                ))}
              </ul>
            </>
          )}
        </div>

        <div className="flex items-center gap-3 border-t border-slate-200 px-4 py-2 text-[10px] text-slate-500 dark:border-slate-800 dark:text-slate-400">
          <span className="flex items-center gap-1">
            <kbd className="rounded border border-slate-200 bg-slate-50 px-1 py-0.5 font-mono text-[10px] dark:border-slate-800 dark:bg-slate-900">
              ↑↓
            </kbd>
            Navigate
          </span>
          <span className="flex items-center gap-1">
            <kbd className="rounded border border-slate-200 bg-slate-50 px-1 py-0.5 font-mono text-[10px] dark:border-slate-800 dark:bg-slate-900">
              <CornerDownLeft size={9} />
            </kbd>
            Open
          </span>
          <span className="flex items-center gap-1">
            <kbd className="rounded border border-slate-200 bg-slate-50 px-1 py-0.5 font-mono text-[10px] dark:border-slate-800 dark:bg-slate-900">
              Esc
            </kbd>
            Close
          </span>
          <span className="ml-auto flex items-center gap-1">
            <Hash size={10} /> tags AND {" "}
            <span className="opacity-70">— all must match</span>
          </span>
        </div>
      </DialogContent>
    </Dialog>
  );
}
