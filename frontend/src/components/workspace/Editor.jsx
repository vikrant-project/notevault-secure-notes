import { useEffect, useMemo, useRef, useState } from "react";
import {
  Check,
  ChevronRight,
  Columns,
  Eye,
  FileText,
  Loader2,
  MoreHorizontal,
  Move,
  Pencil,
  Share2,
  Trash2,
  WifiOff,
} from "lucide-react";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { useWorkspace } from "@/context/WorkspaceContext";
import { Markdown } from "@/components/workspace/Markdown";
import { MoveModal } from "@/components/workspace/MoveModal";
import { ShareModal } from "@/components/workspace/ShareModal";
import { TagInput } from "@/components/workspace/TagInput";
import { toast } from "sonner";

const AUTOSAVE_MS = 800;

function buildBreadcrumb(folders, folderId) {
  if (!folderId) return [];
  const byId = new Map(folders.map((f) => [f.id, f]));
  const chain = [];
  let curr = byId.get(folderId);
  while (curr) {
    chain.unshift(curr);
    curr = curr.parent_id ? byId.get(curr.parent_id) : null;
  }
  return chain;
}

function SaveIndicator({ state, onRetry }) {
  if (state === "saving") {
    return (
      <span
        className="inline-flex items-center gap-1.5 rounded-full bg-slate-100 px-2.5 py-1 text-[11px] font-medium text-slate-600 dark:bg-slate-800 dark:text-slate-300"
        data-testid="save-indicator"
        data-state="saving"
      >
        <Loader2 size={11} className="animate-spin" />
        Saving…
      </span>
    );
  }
  if (state === "saved") {
    return (
      <span
        className="inline-flex items-center gap-1.5 rounded-full bg-emerald-50 px-2.5 py-1 text-[11px] font-medium text-emerald-700 dark:bg-emerald-950/60 dark:text-emerald-300"
        data-testid="save-indicator"
        data-state="saved"
      >
        <Check size={11} />
        Saved
      </span>
    );
  }
  if (state === "error") {
    return (
      <button
        type="button"
        onClick={onRetry}
        className="inline-flex items-center gap-1.5 rounded-full bg-rose-50 px-2.5 py-1 text-[11px] font-medium text-rose-700 hover:bg-rose-100 dark:bg-rose-950/60 dark:text-rose-300"
        data-testid="save-indicator"
        data-state="error"
      >
        <WifiOff size={11} />
        Retry save
      </button>
    );
  }
  if (state === "dirty") {
    return (
      <span
        className="inline-flex items-center gap-1.5 rounded-full bg-amber-50 px-2.5 py-1 text-[11px] font-medium text-amber-700 dark:bg-amber-950/60 dark:text-amber-300"
        data-testid="save-indicator"
        data-state="dirty"
      >
        Unsaved
      </span>
    );
  }
  return null;
}

export function Editor() {
  const {
    currentNote,
    folders,
    saveState,
    setSaveState,
    updateNote,
    deleteNote,
    setSelectedFolderId,
    selectedFolderId,
    tags: allTags,
    reloadNotes,
  } = useWorkspace();

  const [title, setTitle] = useState("");
  const [body, setBody] = useState("");
  const [tags, setTags] = useState([]);
  const [viewMode, setViewMode] = useState("split"); // "split" | "editor" | "preview"
  const [showMove, setShowMove] = useState(false);
  const [showShare, setShowShare] = useState(false);
  const savedRef = useRef({ title: "", body: "", tags: [] });
  const timerRef = useRef(null);
  const lastNoteIdRef = useRef(null);

  // When the note changes, hydrate local state.
  useEffect(() => {
    if (!currentNote) {
      setTitle("");
      setBody("");
      setTags([]);
      savedRef.current = { title: "", body: "", tags: [] };
      lastNoteIdRef.current = null;
      return;
    }
    if (lastNoteIdRef.current !== currentNote.id) {
      setTitle(currentNote.title || "");
      setBody(currentNote.body || "");
      setTags(currentNote.tags || []);
      savedRef.current = {
        title: currentNote.title || "",
        body: currentNote.body || "",
        tags: currentNote.tags || [],
      };
      lastNoteIdRef.current = currentNote.id;
      setSaveState("idle");
    }
  }, [currentNote, setSaveState]);

  const tagsEqual = (a, b) => a.length === b.length && a.every((v, i) => v === b[i]);

  const doSave = useMemo(
    () =>
      async function doSaveInner(force = false) {
        if (!currentNote) return;
        const dirty =
          title !== savedRef.current.title ||
          body !== savedRef.current.body ||
          !tagsEqual(tags, savedRef.current.tags);
        if (!force && !dirty) return;
        try {
          await updateNote(currentNote.id, { title, body, tags });
          savedRef.current = { title, body, tags: [...tags] };
        } catch (e) {
          setSaveState("error");
        }
      },
    [body, tags, currentNote, setSaveState, title, updateNote]
  );

    // Autosave watcher
  useEffect(() => {
    if (!currentNote) return;
    const dirty =
      title !== savedRef.current.title ||
      body !== savedRef.current.body ||
      !tagsEqual(tags, savedRef.current.tags);
    if (!dirty) return;
    setSaveState("dirty");
    if (timerRef.current) clearTimeout(timerRef.current);
    timerRef.current = setTimeout(() => {
      doSave(false);
    }, AUTOSAVE_MS);
    return () => {
      if (timerRef.current) clearTimeout(timerRef.current);
    };
  }, [title, body, tags, currentNote, doSave, setSaveState]);

  // Keyboard shortcuts (Cmd/Ctrl+S global, `n` handled by parent)
  useEffect(() => {
    function onKey(e) {
      const isMod = e.metaKey || e.ctrlKey;
      if (isMod && (e.key === "s" || e.key === "S")) {
        e.preventDefault();
        if (timerRef.current) clearTimeout(timerRef.current);
        doSave(true);
      } else if (e.key === "Escape" && document.activeElement?.tagName?.match(/INPUT|TEXTAREA/)) {
        document.activeElement.blur();
      }
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [doSave]);

  if (!currentNote) {
    return (
      <div
        className="flex flex-1 flex-col items-center justify-center px-8 py-16 text-center"
        data-testid="editor-empty"
      >
        <div className="flex h-14 w-14 items-center justify-center rounded-2xl border border-indigo-100 bg-indigo-50 text-indigo-600 dark:border-indigo-900 dark:bg-indigo-950/60 dark:text-indigo-300">
          <FileText size={26} strokeWidth={1.75} />
        </div>
        <h2 className="mt-5 text-xl font-semibold tracking-tight text-slate-900 dark:text-slate-50">
          Select a note or create a new one
        </h2>
        <p className="mt-2 max-w-sm text-sm text-slate-500 dark:text-slate-400">
          Pick a note from the list, or press <kbd className="rounded border border-slate-200 bg-slate-50 px-1.5 py-0.5 font-mono text-[11px] dark:border-slate-800 dark:bg-slate-900">N</kbd> to start a new one in the current folder.
        </p>
      </div>
    );
  }

  const crumbs = buildBreadcrumb(folders, currentNote.folder_id);

  async function handleDelete() {
    if (!window.confirm("Move this note to Trash?")) return;
    await deleteNote(currentNote.id);
    toast.success("Moved to Trash.");
  }

  return (
    <div className="flex flex-1 flex-col overflow-hidden" data-testid="editor">
      <div className="flex flex-wrap items-center gap-2 border-b border-slate-200 bg-white/70 px-4 py-3 backdrop-blur-sm dark:border-slate-800 dark:bg-slate-900/40">
        <div className="flex min-w-0 flex-1 flex-col gap-1">
          <nav className="flex items-center gap-1 text-[11px] text-slate-500 dark:text-slate-400" data-testid="editor-breadcrumb">
            <button
              type="button"
              className="hover:text-slate-800 dark:hover:text-slate-200"
              onClick={() => setSelectedFolderId(null)}
            >
              Unfiled
            </button>
            {crumbs.map((c) => (
              <span key={c.id} className="flex items-center gap-1">
                <ChevronRight size={10} className="text-slate-300" />
                <button
                  type="button"
                  onClick={() => setSelectedFolderId(c.id)}
                  className={`hover:text-slate-800 dark:hover:text-slate-200 ${
                    selectedFolderId === c.id ? "font-medium text-slate-800 dark:text-slate-200" : ""
                  }`}
                >
                  {c.name}
                </button>
              </span>
            ))}
          </nav>
          <input
            type="text"
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            placeholder="Untitled"
            maxLength={200}
            className="w-full bg-transparent text-xl font-semibold tracking-tight text-slate-900 placeholder:text-slate-400 focus:outline-none dark:text-slate-50"
            data-testid="editor-title-input"
          />
          <TagInput value={tags} onChange={setTags} suggestions={allTags} />
        </div>
        <div className="flex items-center gap-2">
          <SaveIndicator state={saveState} onRetry={() => doSave(true)} />
          <div className="flex overflow-hidden rounded-lg border border-slate-200 dark:border-slate-800">
            <button
              type="button"
              onClick={() => setViewMode("editor")}
              className={`inline-flex h-8 items-center gap-1 px-2 text-xs ${
                viewMode === "editor"
                  ? "bg-slate-900 text-white dark:bg-slate-100 dark:text-slate-900"
                  : "bg-white text-slate-600 hover:bg-slate-50 dark:bg-slate-900 dark:text-slate-300 dark:hover:bg-slate-800"
              }`}
              title="Editor only"
              data-testid="view-mode-editor"
            >
              <Pencil size={12} />
            </button>
            <button
              type="button"
              onClick={() => setViewMode("split")}
              className={`inline-flex h-8 items-center gap-1 border-x border-slate-200 px-2 text-xs dark:border-slate-800 ${
                viewMode === "split"
                  ? "bg-slate-900 text-white dark:bg-slate-100 dark:text-slate-900"
                  : "bg-white text-slate-600 hover:bg-slate-50 dark:bg-slate-900 dark:text-slate-300 dark:hover:bg-slate-800"
              }`}
              title="Split view"
              data-testid="view-mode-split"
            >
              <Columns size={12} />
            </button>
            <button
              type="button"
              onClick={() => setViewMode("preview")}
              className={`inline-flex h-8 items-center gap-1 px-2 text-xs ${
                viewMode === "preview"
                  ? "bg-slate-900 text-white dark:bg-slate-100 dark:text-slate-900"
                  : "bg-white text-slate-600 hover:bg-slate-50 dark:bg-slate-900 dark:text-slate-300 dark:hover:bg-slate-800"
              }`}
              title="Preview only"
              data-testid="view-mode-preview"
            >
              <Eye size={12} />
            </button>
          </div>
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <button
                type="button"
                className="inline-flex h-8 w-8 items-center justify-center rounded-lg border border-slate-200 bg-white text-slate-600 hover:bg-slate-50 dark:border-slate-800 dark:bg-slate-900 dark:text-slate-300 dark:hover:bg-slate-800"
                aria-label="Note actions"
                data-testid="editor-menu-button"
              >
                <MoreHorizontal size={14} />
              </button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end" className="w-40">
              <DropdownMenuItem onClick={() => setShowMove(true)} data-testid="editor-menu-move">
                <Move size={14} className="mr-2" /> Move…
              </DropdownMenuItem>
              <DropdownMenuItem onClick={() => setShowShare(true)} data-testid="editor-menu-share">
                <Share2 size={14} className="mr-2" /> Share…
              </DropdownMenuItem>
              <DropdownMenuSeparator />
              <DropdownMenuItem
                onClick={handleDelete}
                className="text-rose-600 focus:text-rose-700"
                data-testid="editor-menu-delete"
              >
                <Trash2 size={14} className="mr-2" /> Delete
              </DropdownMenuItem>
            </DropdownMenuContent>
          </DropdownMenu>
        </div>
      </div>

      <div className="flex flex-1 overflow-hidden">
        {(viewMode === "editor" || viewMode === "split") && (
          <div className="flex-1 overflow-hidden">
            <textarea
              value={body}
              onChange={(e) => setBody(e.target.value)}
              placeholder="Start writing in Markdown…"
              className="h-full w-full resize-none bg-transparent p-6 font-mono text-sm leading-7 text-slate-800 placeholder:text-slate-400 focus:outline-none dark:text-slate-100"
              spellCheck
              data-testid="editor-body-textarea"
            />
          </div>
        )}
        {viewMode === "split" && (
          <div className="w-px bg-slate-200 dark:bg-slate-800" aria-hidden="true" />
        )}
        {(viewMode === "preview" || viewMode === "split") && (
          <div className="flex-1 overflow-y-auto bg-slate-50/60 p-6 dark:bg-slate-900/30">
            <Markdown>{body}</Markdown>
          </div>
        )}
      </div>

      <MoveModal
        open={showMove}
        onClose={() => setShowMove(false)}
        mode="note"
        sourceId={currentNote.id}
      />
      <ShareModal
        open={showShare}
        onClose={() => setShowShare(false)}
        noteId={currentNote.id}
        noteTitle={currentNote.title}
        onSharesChanged={() => reloadNotes(selectedFolderId)}
      />
    </div>
  );
}
