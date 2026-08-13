import { useState } from "react";
import {
  ChevronDown,
  ChevronRight,
  Folder,
  FolderPlus,
  MoreHorizontal,
  Move,
  Pencil,
  Trash2,
} from "lucide-react";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { useNavigate } from "react-router-dom";
import { toast } from "sonner";
import { useWorkspace } from "@/context/WorkspaceContext";
import { MoveModal } from "@/components/workspace/MoveModal";

const MAX_DEPTH_VALUE = 4;

function InlineRename({ initial, onCancel, onCommit }) {
  const [val, setVal] = useState(initial);
  return (
    <input
      autoFocus
      value={val}
      onChange={(e) => setVal(e.target.value)}
      onBlur={() => onCommit(val)}
      onKeyDown={(e) => {
        if (e.key === "Enter") onCommit(val);
        if (e.key === "Escape") onCancel();
      }}
      className="h-6 flex-1 rounded border border-indigo-500 bg-white px-1.5 text-sm text-slate-900 focus:outline-none dark:bg-slate-950 dark:text-slate-100"
      data-testid="folder-rename-input"
    />
  );
}

/**
 * FolderRow is now a NON-recursive component. FolderTree flattens the tree and
 * renders one FolderRow per visible node, using `level` for indentation.
 */
export function FolderRow({ node, level }) {
  const {
    selectedFolderId,
    setSelectedFolderId,
    expanded,
    toggleExpanded,
    createFolder,
    renameFolder,
    deleteFolder,
  } = useWorkspace();
  const [renaming, setRenaming] = useState(false);
  const [showMove, setShowMove] = useState(false);
  const navigate = useNavigate();

  const isOpen = expanded.has(node.id);
  const isActive = selectedFolderId === node.id;
  const canNest = node.depth < MAX_DEPTH_VALUE;
  const hasChildren = node.children && node.children.length > 0;

  async function handleNewSubfolder() {
    const name = window.prompt("New subfolder name", "New folder");
    if (!name) return;
    try {
      await createFolder(name, node.id);
    } catch (e) {
      toast.error(e.message || "Could not create folder.");
    }
  }

  async function handleDelete() {
    if (!window.confirm(`Move "${node.name}" and everything in it to Trash?`)) return;
    await deleteFolder(node.id);
    toast.success("Moved to Trash.");
  }

  const rowClass = isActive
    ? "bg-indigo-50 text-indigo-900 dark:bg-indigo-950/50 dark:text-indigo-100"
    : "text-slate-700 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800/70";

  return (
    <div
      className={`group flex items-center gap-1 rounded-md px-1.5 py-1 text-sm transition-colors ${rowClass}`}
      style={{ paddingLeft: `${level * 12 + 6}px` }}
      data-testid={`folder-row-${node.id}`}
    >
      <button
        type="button"
        onClick={() => hasChildren && toggleExpanded(node.id)}
        className={`flex h-5 w-5 shrink-0 items-center justify-center rounded text-slate-400 hover:text-slate-700 dark:hover:text-slate-200 ${
          hasChildren ? "" : "invisible"
        }`}
        aria-label={isOpen ? "Collapse" : "Expand"}
        data-testid={`folder-toggle-${node.id}`}
      >
        {isOpen ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
      </button>
      <Folder size={14} className={isActive ? "text-indigo-600" : "text-slate-400"} />
      {renaming ? (
        <InlineRename
          initial={node.name}
          onCancel={() => setRenaming(false)}
          onCommit={async (val) => {
            const name = val.trim();
            setRenaming(false);
            if (!name || name === node.name) return;
            try {
              await renameFolder(node.id, name);
            } catch (e) {
              toast.error(e.message || "Rename failed.");
            }
          }}
        />
      ) : (
        <button
          type="button"
          onClick={() => {
            setSelectedFolderId(node.id);
            navigate("/app");
          }}
          className="min-w-0 flex-1 truncate text-left"
          data-testid={`folder-select-${node.id}`}
        >
          {node.name}
        </button>
      )}
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <button
            type="button"
            className="flex h-6 w-6 shrink-0 items-center justify-center rounded text-slate-400 opacity-0 transition-opacity group-hover:opacity-100 hover:bg-slate-200 hover:text-slate-700 focus:opacity-100 dark:hover:bg-slate-800 dark:hover:text-slate-200"
            aria-label="Folder actions"
            onClick={(e) => e.stopPropagation()}
            data-testid={`folder-menu-${node.id}`}
          >
            <MoreHorizontal size={14} />
          </button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="start" className="w-48">
          <DropdownMenuItem
            onClick={() => setRenaming(true)}
            data-testid={`folder-menu-rename-${node.id}`}
          >
            <Pencil size={14} className="mr-2" /> Rename
          </DropdownMenuItem>
          {canNest ? (
            <DropdownMenuItem
              onClick={handleNewSubfolder}
              data-testid={`folder-menu-newsub-${node.id}`}
            >
              <FolderPlus size={14} className="mr-2" /> New subfolder
            </DropdownMenuItem>
          ) : (
            <DropdownMenuItem
              disabled
              onSelect={(e) => e.preventDefault()}
              title="Max nesting reached"
              data-testid={`folder-menu-newsub-disabled-${node.id}`}
            >
              <FolderPlus size={14} className="mr-2" /> New subfolder
              <span className="ml-auto text-[10px] font-medium text-amber-600">
                max
              </span>
            </DropdownMenuItem>
          )}
          <DropdownMenuItem
            onClick={() => setShowMove(true)}
            data-testid={`folder-menu-move-${node.id}`}
          >
            <Move size={14} className="mr-2" /> Move to…
          </DropdownMenuItem>
          <DropdownMenuSeparator />
          <DropdownMenuItem
            onClick={handleDelete}
            className="text-rose-600 focus:text-rose-700"
            data-testid={`folder-menu-delete-${node.id}`}
          >
            <Trash2 size={14} className="mr-2" /> Delete
          </DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>
      <MoveModal
        open={showMove}
        onClose={() => setShowMove(false)}
        mode="folder"
        sourceId={node.id}
      />
    </div>
  );
}
