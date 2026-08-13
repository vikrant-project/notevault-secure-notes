import { useCallback, useEffect, useState } from "react";
import { formatDistanceToNow } from "date-fns";
import { Folder, FileText, Trash2, RotateCcw, X } from "lucide-react";
import { toast } from "sonner";
import { api } from "@/lib/api";
import { useWorkspace } from "@/context/WorkspaceContext";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";

function relTime(iso) {
  if (!iso) return "";
  try {
    return formatDistanceToNow(new Date(iso), { addSuffix: true });
  } catch {
    return "";
  }
}

export default function TrashPage() {
  const { reloadFolders, reloadNotes, selectedFolderId } = useWorkspace();
  const [data, setData] = useState({ folders: [], notes: [] });
  const [loading, setLoading] = useState(true);
  const [confirmEmpty, setConfirmEmpty] = useState(false);

  const reload = useCallback(async () => {
    setLoading(true);
    try {
      const d = await api.trash.list();
      setData(d);
    } catch (e) {
      toast.error(e.message || "Could not load Trash.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    reload();
  }, [reload]);

  async function restoreFolder(id) {
    try {
      await api.folders.restore(id);
      toast.success("Folder restored.");
      await Promise.all([reload(), reloadFolders(), reloadNotes(selectedFolderId)]);
    } catch (e) {
      toast.error(e.message || "Could not restore folder.");
    }
  }

  async function restoreNote(id) {
    try {
      const n = await api.notes.restore(id);
      toast.success(`Note restored to ${n.folder_id ? "its folder" : "Unfiled"}.`);
      await Promise.all([reload(), reloadNotes(selectedFolderId)]);
    } catch (e) {
      toast.error(e.message || "Could not restore note.");
    }
  }

  async function permanentDeleteNote(id) {
    if (!window.confirm("Permanently delete this note? This can't be undone.")) return;
    try {
      await api.notes.permanentDelete(id);
      toast.success("Note deleted forever.");
      await reload();
    } catch (e) {
      toast.error(e.message || "Could not delete note.");
    }
  }

  async function handleEmpty() {
    try {
      await api.trash.empty();
      toast.success("Trash emptied.");
      setConfirmEmpty(false);
      await Promise.all([reload(), reloadFolders(), reloadNotes(selectedFolderId)]);
    } catch (e) {
      toast.error(e.message || "Could not empty Trash.");
    }
  }

  const totalCount = (data.folders?.length || 0) + (data.notes?.length || 0);

  return (
    <div className="min-h-[calc(100vh-3.5rem)] px-6 py-8" data-testid="trash-view">
      <div className="mx-auto max-w-4xl">
        <div className="mb-6 flex items-end justify-between gap-4">
          <div>
            <h1 className="flex items-center gap-2 text-2xl font-bold tracking-tight text-slate-900 dark:text-slate-50">
              <Trash2 size={22} className="text-slate-400" />
              Trash
            </h1>
            <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
              Items are permanently deleted after 30 days.
              {loading ? " Loading…" : totalCount === 0 ? " Trash is empty." : ` ${totalCount} item${totalCount === 1 ? "" : "s"}.`}
            </p>
          </div>
          <button
            type="button"
            onClick={() => setConfirmEmpty(true)}
            disabled={loading || totalCount === 0}
            className="inline-flex h-9 items-center gap-1.5 rounded-lg border border-rose-200 bg-rose-50 px-3 text-sm font-medium text-rose-700 hover:bg-rose-100 disabled:cursor-not-allowed disabled:opacity-50 dark:border-rose-900 dark:bg-rose-950/40 dark:text-rose-300"
            data-testid="trash-empty-button"
          >
            <X size={14} /> Empty trash
          </button>
        </div>

        <section className="mb-8" data-testid="trash-folders-section">
          <h2 className="mb-2 text-xs font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400">
            Folders
          </h2>
          <div className="rounded-xl border border-slate-200 bg-white dark:border-slate-800 dark:bg-slate-900">
            {data.folders.length === 0 ? (
              <p className="p-6 text-sm text-slate-500 dark:text-slate-400">
                No folders in Trash.
              </p>
            ) : (
              <ul className="divide-y divide-slate-100 dark:divide-slate-800">
                {data.folders.map((f) => (
                  <li
                    key={f.id}
                    className="flex items-center justify-between gap-3 px-4 py-3"
                    data-testid={`trash-folder-row-${f.id}`}
                  >
                    <div className="flex min-w-0 items-center gap-2">
                      <Folder size={16} className="text-slate-400" />
                      <div className="min-w-0">
                        <p className="truncate text-sm font-medium text-slate-900 dark:text-slate-100">
                          {f.name}
                        </p>
                        <p className="text-xs text-slate-500 dark:text-slate-400">
                          Deleted {relTime(f.deleted_at)}
                        </p>
                      </div>
                    </div>
                    <div className="flex items-center gap-2">
                      <button
                        type="button"
                        onClick={() => restoreFolder(f.id)}
                        className="inline-flex h-8 items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-2.5 text-xs font-medium text-slate-700 hover:bg-slate-50 dark:border-slate-800 dark:bg-slate-900 dark:text-slate-200 dark:hover:bg-slate-800"
                        data-testid={`trash-restore-folder-${f.id}`}
                      >
                        <RotateCcw size={12} /> Restore
                      </button>
                      <button
                        type="button"
                        onClick={() => permanentDeleteFolder(f.id)}
                        className="inline-flex h-8 items-center gap-1.5 rounded-lg border border-rose-200 bg-rose-50 px-2.5 text-xs font-medium text-rose-700 hover:bg-rose-100 dark:border-rose-900 dark:bg-rose-950/40 dark:text-rose-300"
                        data-testid={`trash-perm-folder-${f.id}`}
                      >
                        <Trash2 size={12} /> Delete forever
                      </button>
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </div>
        </section>

        <section data-testid="trash-notes-section">
          <h2 className="mb-2 text-xs font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400">
            Notes
          </h2>
          <div className="rounded-xl border border-slate-200 bg-white dark:border-slate-800 dark:bg-slate-900">
            {data.notes.length === 0 ? (
              <p className="p-6 text-sm text-slate-500 dark:text-slate-400">
                No notes in Trash.
              </p>
            ) : (
              <ul className="divide-y divide-slate-100 dark:divide-slate-800">
                {data.notes.map((n) => (
                  <li
                    key={n.id}
                    className="flex items-center justify-between gap-3 px-4 py-3"
                    data-testid={`trash-note-row-${n.id}`}
                  >
                    <div className="flex min-w-0 items-center gap-2">
                      <FileText size={16} className="text-slate-400" />
                      <div className="min-w-0">
                        <p className="truncate text-sm font-medium text-slate-900 dark:text-slate-100">
                          {n.title || "Untitled"}
                        </p>
                        <p className="line-clamp-1 text-xs text-slate-500 dark:text-slate-400">
                          {n.snippet || "Empty note"} · Deleted {relTime(n.deleted_at)}
                        </p>
                      </div>
                    </div>
                    <div className="flex items-center gap-2">
                      <button
                        type="button"
                        onClick={() => restoreNote(n.id)}
                        className="inline-flex h-8 items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-2.5 text-xs font-medium text-slate-700 hover:bg-slate-50 dark:border-slate-800 dark:bg-slate-900 dark:text-slate-200 dark:hover:bg-slate-800"
                        data-testid={`trash-restore-note-${n.id}`}
                      >
                        <RotateCcw size={12} /> Restore
                      </button>
                      <button
                        type="button"
                        onClick={() => permanentDeleteNote(n.id)}
                        className="inline-flex h-8 items-center gap-1.5 rounded-lg border border-rose-200 bg-rose-50 px-2.5 text-xs font-medium text-rose-700 hover:bg-rose-100 dark:border-rose-900 dark:bg-rose-950/40 dark:text-rose-300"
                        data-testid={`trash-perm-note-${n.id}`}
                      >
                        <Trash2 size={12} /> Delete forever
                      </button>
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </div>
        </section>
      </div>

      <Dialog open={confirmEmpty} onOpenChange={setConfirmEmpty}>
        <DialogContent data-testid="empty-trash-modal">
          <DialogHeader>
            <DialogTitle>Empty Trash?</DialogTitle>
            <DialogDescription>
              This will permanently delete all {totalCount} item{totalCount === 1 ? "" : "s"} in Trash. This action cannot be undone.
            </DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <button
              type="button"
              onClick={() => setConfirmEmpty(false)}
              className="h-9 rounded-lg border border-slate-200 bg-white px-3 text-sm font-medium text-slate-700 hover:bg-slate-50 dark:border-slate-800 dark:bg-slate-900 dark:text-slate-200 dark:hover:bg-slate-800"
              data-testid="empty-trash-cancel"
            >
              Cancel
            </button>
            <button
              type="button"
              onClick={handleEmpty}
              className="inline-flex h-9 items-center gap-1.5 rounded-lg bg-rose-600 px-3 text-sm font-medium text-white shadow-sm hover:bg-rose-700"
              data-testid="empty-trash-confirm"
            >
              <Trash2 size={14} /> Empty forever
            </button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}
