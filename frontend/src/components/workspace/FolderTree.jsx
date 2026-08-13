import { useMemo } from "react";
import { Folder, Plus } from "lucide-react";
import { useNavigate } from "react-router-dom";
import { toast } from "sonner";
import { useWorkspace } from "@/context/WorkspaceContext";
import { FolderRow } from "@/components/workspace/FolderRow";

function buildFlatList(folders) {
  const byId = new Map();
  folders.forEach((f) => byId.set(f.id, { ...f, children: [] }));
  const roots = [];
  byId.forEach((node) => {
    if (node.parent_id && byId.has(node.parent_id)) {
      byId.get(node.parent_id).children.push(node);
    } else {
      roots.push(node);
    }
  });
  const sortRec = (nodes) => {
    nodes.sort((a, b) => a.name.localeCompare(b.name));
    nodes.forEach((n) => sortRec(n.children));
  };
  sortRec(roots);
  return roots;
}

function flatten(nodes, expanded, level = 0, out = []) {
  for (const n of nodes) {
    out.push({ node: n, level });
    if (expanded.has(n.id) && n.children.length) {
      flatten(n.children, expanded, level + 1, out);
    }
  }
  return out;
}

export function FolderTree() {
  const {
    folders,
    selectedFolderId,
    setSelectedFolderId,
    createFolder,
    loadingFolders,
    expanded,
  } = useWorkspace();
  const navigate = useNavigate();
  const flat = useMemo(() => {
    const tree = buildFlatList(folders || []);
    return flatten(tree, expanded);
  }, [folders, expanded]);

  async function handleNewRootFolder() {
    const name = window.prompt("New folder name", "New folder");
    if (!name) return;
    try {
      await createFolder(name, null);
    } catch (e) {
      toast.error(e.message || "Could not create folder.");
    }
  }

  const rootActive = selectedFolderId === null;

  return (
    <div className="p-3" data-testid="folder-tree">
      <div className="mb-2 flex items-center justify-between px-1.5">
        <span className="text-xs font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400">
          Folders
        </span>
        <button
          type="button"
          onClick={handleNewRootFolder}
          className="flex h-6 w-6 items-center justify-center rounded text-slate-400 hover:bg-slate-100 hover:text-indigo-600 dark:hover:bg-slate-800 dark:hover:text-indigo-400"
          aria-label="New folder"
          data-testid="new-root-folder-button"
        >
          <Plus size={14} />
        </button>
      </div>

      <button
        type="button"
        onClick={() => {
          setSelectedFolderId(null);
          navigate("/app");
        }}
        className={`mb-1 flex w-full items-center gap-2 rounded-md px-2 py-1 text-sm transition-colors ${
          rootActive
            ? "bg-indigo-50 text-indigo-900 dark:bg-indigo-950/50 dark:text-indigo-100"
            : "text-slate-700 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800/70"
        }`}
        data-testid="folder-select-root"
      >
        <Folder size={14} className={rootActive ? "text-indigo-600" : "text-slate-400"} />
        <span>Unfiled</span>
      </button>

      {loadingFolders ? (
        <div className="p-3 text-xs text-slate-400">Loading…</div>
      ) : flat.length === 0 ? (
        <div className="mt-4 rounded-lg border border-dashed border-slate-200 bg-white/40 p-4 text-center text-xs text-slate-500 dark:border-slate-800 dark:bg-slate-900/40 dark:text-slate-400">
          <div className="mb-1 font-medium text-slate-700 dark:text-slate-300">
            No folders yet
          </div>
          Create your first folder to start organizing.
        </div>
      ) : (
        <div className="mt-1 space-y-0.5">
          {flat.map((row) => (
            <FolderRow key={row.node.id} node={row.node} level={row.level} />
          ))}
        </div>
      )}
    </div>
  );
}
