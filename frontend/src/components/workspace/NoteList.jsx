import { formatDistanceToNow } from "date-fns";
import { FileText, Plus, Share2 } from "lucide-react";
import { useWorkspace } from "@/context/WorkspaceContext";
import { TagChip } from "@/components/workspace/TagChip";
import { toast } from "sonner";

function relTime(iso) {
  if (!iso) return "";
  try {
    return formatDistanceToNow(new Date(iso), { addSuffix: true });
  } catch {
    return "";
  }
}

export function NoteList() {
  const {
    folders,
    notes,
    loadingNotes,
    selectedFolderId,
    selectedNoteId,
    openNote,
    createNote,
  } = useWorkspace();

  const currentFolderName =
    selectedFolderId === null
      ? "Unfiled"
      : folders.find((f) => f.id === selectedFolderId)?.name || "Folder";

  async function handleNewNote() {
    try {
      await createNote(selectedFolderId);
    } catch (e) {
      toast.error(e.message || "Could not create note.");
    }
  }

  return (
    <div
      className="flex w-full flex-col border-r border-slate-200 bg-white/60 md:w-[320px] md:min-w-[320px] dark:border-slate-800 dark:bg-slate-900/40"
      data-testid="note-list"
    >
      <div className="flex items-center justify-between border-b border-slate-200 px-4 py-3 dark:border-slate-800">
        <div>
          <h2 className="truncate text-sm font-semibold tracking-tight text-slate-900 dark:text-slate-100">
            {currentFolderName}
          </h2>
          <p className="text-[11px] uppercase tracking-wider text-slate-500 dark:text-slate-400">
            {notes.length} {notes.length === 1 ? "note" : "notes"}
          </p>
        </div>
        <button
          type="button"
          onClick={handleNewNote}
          className="inline-flex h-8 items-center gap-1.5 rounded-lg bg-indigo-600 px-2.5 text-xs font-medium text-white shadow-sm hover:bg-indigo-700 focus:outline-none focus:ring-2 focus:ring-indigo-500 focus:ring-offset-2"
          data-testid="new-note-button"
        >
          <Plus size={14} /> New note
        </button>
      </div>

      <div className="flex-1 overflow-y-auto">
        {loadingNotes ? (
          <div className="p-4 text-xs text-slate-400">Loading…</div>
        ) : notes.length === 0 ? (
          <div className="flex h-full flex-col items-center justify-center px-6 text-center">
            <FileText size={22} className="text-slate-300 dark:text-slate-600" />
            <p className="mt-2 text-sm font-medium text-slate-700 dark:text-slate-200">
              No notes in this folder yet.
            </p>
            <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
              Start with a fresh page — you can always move it later.
            </p>
            <button
              type="button"
              onClick={handleNewNote}
              className="mt-4 inline-flex h-8 items-center gap-1.5 rounded-lg bg-indigo-600 px-3 text-xs font-medium text-white shadow-sm hover:bg-indigo-700"
              data-testid="new-note-empty-button"
            >
              <Plus size={12} /> New note
            </button>
          </div>
        ) : (
          <ul className="divide-y divide-slate-100 dark:divide-slate-800/70">
            {notes.map((n) => {
              const active = selectedNoteId === n.id;
              return (
                <li key={n.id}>
                  <button
                    type="button"
                    onClick={() => openNote(n.id)}
                    className={`flex w-full flex-col gap-1 px-4 py-3 text-left transition-colors ${
                      active
                        ? "bg-indigo-50/70 dark:bg-indigo-950/40"
                        : "hover:bg-slate-50 dark:hover:bg-slate-800/60"
                    }`}
                    data-testid={`note-row-${n.id}`}
                  >
                    <div className="flex items-baseline justify-between gap-2">
                      <span className="flex min-w-0 items-center gap-1.5">
                        <span className="truncate text-sm font-medium text-slate-900 dark:text-slate-100">
                          {n.title || "Untitled"}
                        </span>
                        {n.has_active_share ? (
                          <Share2
                            size={11}
                            className="shrink-0 text-indigo-500"
                            aria-label="Has an active share link"
                            data-testid={`note-share-indicator-${n.id}`}
                          />
                        ) : null}
                      </span>
                      <span className="whitespace-nowrap text-[10px] text-slate-400">
                        {relTime(n.updated_at)}
                      </span>
                    </div>
                    <span className="line-clamp-2 text-xs text-slate-500 dark:text-slate-400">
                      {n.snippet || "Empty note"}
                    </span>
                    {(n.tags || []).length > 0 && (
                      <div className="mt-1 flex flex-wrap items-center gap-1">
                        {(n.tags || []).slice(0, 3).map((t) => (
                          <TagChip key={t} label={t} size="xs" />
                        ))}
                        {(n.tags || []).length > 3 && (
                          <span className="text-[10px] font-medium text-slate-400">
                            +{n.tags.length - 3}
                          </span>
                        )}
                      </div>
                    )}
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
