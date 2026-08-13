import { useEffect, useMemo, useState } from "react";
import { ChevronRight, Folder, FolderX } from "lucide-react";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { useWorkspace } from "@/context/WorkspaceContext";
import { toast } from "sonner";

function buildTree(folders) {
  const byId = new Map();
  folders.forEach((f) => byId.set(f.id, { ...f, children: [] }));
  const roots = [];
  byId.forEach((node) => {
    if (node.parent_id && byId.has(node.parent_id)) byId.get(node.parent_id).children.push(node);
    else roots.push(node);
  });
  const sortRec = (nodes) => {
    nodes.sort((a, b) => a.name.localeCompare(b.name));
    nodes.forEach((n) => sortRec(n.children));
  };
  sortRec(roots);
  return roots;
}

function collectDescendantIds(folder, byParent) {
  const out = new Set();
  const stack = [folder.id];
  while (stack.length) {
    const id = stack.pop();
    out.add(id);
    (byParent.get(id) || []).forEach((c) => stack.push(c.id));
  }
  return out;
}

/**
 * MoveModal
 * mode: "folder" | "note"
 * sourceId: the folder or note id to move
 */
export function MoveModal({ open, onClose, mode, sourceId }) {
  const { folders, moveFolder, updateNote, currentNote } = useWorkspace();
  const [busy, setBusy] = useState(false);

  const tree = useMemo(() => buildTree(folders || []), [folders]);

  const disabledIds = useMemo(() => {
    if (mode !== "folder") return new Set();
    const src = folders.find((f) => f.id === sourceId);
    if (!src) return new Set();
    const byParent = new Map();
    folders.forEach((f) => {
      const key = f.parent_id;
      const arr = byParent.get(key) || [];
      arr.push(f);
      byParent.set(key, arr);
    });
    return collectDescendantIds(src, byParent);
  }, [folders, mode, sourceId]);

  const sourceFolderDepth = useMemo(() => {
    if (mode !== "folder") return 0;
    return folders.find((f) => f.id === sourceId)?.depth ?? 0;
  }, [folders, mode, sourceId]);

  const subtreeMaxDepth = useMemo(() => {
    if (mode !== "folder") return 0;
    return Math.max(
      ...folders
        .filter((f) => disabledIds.has(f.id))
        .map((f) => f.depth)
    );
  }, [folders, mode, disabledIds]);

  const [selectedTarget, setSelectedTarget] = useState(null);

  useEffect(() => {
    if (!open) setSelectedTarget(null);
  }, [open]);

  async function handleConfirm() {
    setBusy(true);
    try {
      if (mode === "folder") {
        await moveFolder(sourceId, selectedTarget); // null = root
        toast.success("Folder moved.");
      } else if (mode === "note") {
        await updateNote(sourceId, { folder_id: selectedTarget }, { silent: true });
        toast.success("Note moved.");
      }
      onClose();
    } catch (e) {
      // toasts already fired inside context helpers if from API
      if (e?.code === "MAX_DEPTH" || e?.code === "CYCLE") toast.error(e.message);
    } finally {
      setBusy(false);
    }
  }

  function renderNode(node, level) {
    const isDisabled = disabledIds.has(node.id);
    // Depth guard: only disable when moving a folder AND the whole moved
    // subtree would exceed max depth (4). If target depth = node.depth + 1 and
    // subtree spans (subtreeMaxDepth - sourceFolderDepth) more levels, then
    // the deepest node's new depth = node.depth + 1 + (subtreeMaxDepth - sourceFolderDepth).
    let depthBlocked = false;
    if (mode === "folder") {
      const newSourceDepth = node.depth + 1;
      const delta = newSourceDepth - sourceFolderDepth;
      if (subtreeMaxDepth + delta > 4) depthBlocked = true;
    }
    const disabled = isDisabled || depthBlocked;
    const selected = selectedTarget === node.id;
    return (
      <div key={node.id}>
        <button
          type="button"
          disabled={disabled}
          onClick={() => setSelectedTarget(node.id)}
          className={`flex w-full items-center gap-1.5 rounded-md px-2 py-1.5 text-sm transition-colors ${
            selected
              ? "bg-indigo-50 text-indigo-900 ring-1 ring-inset ring-indigo-300 dark:bg-indigo-950/50 dark:text-indigo-100 dark:ring-indigo-800"
              : disabled
                ? "cursor-not-allowed text-slate-400"
                : "text-slate-700 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800/60"
          }`}
          style={{ paddingLeft: `${level * 16 + 8}px` }}
          data-testid={`move-target-${node.id}`}
          title={isDisabled ? "Not allowed: descendant of source" : depthBlocked ? "Would exceed max depth" : ""}
        >
          <Folder size={14} className={selected ? "text-indigo-600" : "text-slate-400"} />
          <span className="truncate">{node.name}</span>
          {depthBlocked && !isDisabled && (
            <span className="ml-auto text-[10px] font-medium text-amber-600">max depth</span>
          )}
        </button>
        {!isDisabled && node.children.length > 0 && (
          <div>{node.children.map((c) => renderNode(c, level + 1))}</div>
        )}
      </div>
    );
  }

  return (
    <Dialog open={open} onOpenChange={(v) => (!v ? onClose() : null)}>
      <DialogContent data-testid="move-modal">
        <DialogHeader>
          <DialogTitle>Move {mode === "folder" ? "folder" : "note"}</DialogTitle>
          <DialogDescription>
            Pick a destination folder. Choose <span className="font-medium">Unfiled</span> to move
            to the root.
          </DialogDescription>
        </DialogHeader>

        <div className="max-h-[360px] overflow-y-auto rounded-lg border border-slate-200 bg-slate-50/60 p-2 dark:border-slate-800 dark:bg-slate-900/40">
          <button
            type="button"
            onClick={() => setSelectedTarget(null)}
            className={`flex w-full items-center gap-1.5 rounded-md px-2 py-1.5 text-sm transition-colors ${
              selectedTarget === null
                ? "bg-indigo-50 text-indigo-900 ring-1 ring-inset ring-indigo-300 dark:bg-indigo-950/50 dark:text-indigo-100 dark:ring-indigo-800"
                : "text-slate-700 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800/60"
            }`}
            data-testid="move-target-root"
          >
            <FolderX size={14} className="text-slate-400" />
            <span>Unfiled (root)</span>
          </button>
          {tree.length === 0 ? (
            <p className="p-3 text-xs text-slate-500">No folders yet.</p>
          ) : (
            <div className="mt-1 space-y-0.5">
              {tree.map((n) => renderNode(n, 0))}
            </div>
          )}
        </div>

        <DialogFooter>
          <button
            type="button"
            onClick={onClose}
            className="h-9 rounded-lg border border-slate-200 bg-white px-3 text-sm font-medium text-slate-700 hover:bg-slate-50 dark:border-slate-800 dark:bg-slate-900 dark:text-slate-200 dark:hover:bg-slate-800"
            data-testid="move-cancel-button"
          >
            Cancel
          </button>
          <button
            type="button"
            onClick={handleConfirm}
            disabled={busy}
            className="inline-flex h-9 items-center gap-1.5 rounded-lg bg-indigo-600 px-3 text-sm font-medium text-white shadow-sm hover:bg-indigo-700 focus:outline-none focus:ring-2 focus:ring-indigo-500 focus:ring-offset-2 disabled:opacity-60"
            data-testid="move-confirm-button"
          >
            <ChevronRight size={14} /> Move here
          </button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
