import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import { toast } from "sonner";
import { api } from "@/lib/api";

const WorkspaceContext = createContext(null);

const EXPANDED_KEY = "notevault_expanded";

function loadExpanded() {
  try {
    const raw = localStorage.getItem(EXPANDED_KEY);
    if (!raw) return new Set();
    const arr = JSON.parse(raw);
    return new Set(Array.isArray(arr) ? arr : []);
  } catch {
    return new Set();
  }
}

function saveExpanded(set) {
  try {
    localStorage.setItem(EXPANDED_KEY, JSON.stringify([...set]));
  } catch {
    /* ignore */
  }
}

export function WorkspaceProvider({ children }) {
  const [folders, setFolders] = useState([]);
  const [notesByFolder, setNotesByFolder] = useState({});
  const [selectedFolderId, setSelectedFolderIdState] = useState(null);
  const [selectedNoteId, setSelectedNoteId] = useState(null);
  const [currentNote, setCurrentNote] = useState(null);
  const [saveState, setSaveState] = useState("idle");
  const [expanded, setExpanded] = useState(loadExpanded);
  const [loadingFolders, setLoadingFolders] = useState(true);
  const [loadingNotes, setLoadingNotes] = useState(false);
  const [tags, setTags] = useState([]);
  const [selectedTags, setSelectedTags] = useState([]);
  const [recentNotes, setRecentNotes] = useState([]);
  const notesFolderRef = useRef(null);

  const setExpandedPersist = useCallback((updater) => {
    setExpanded((prev) => {
      const next = typeof updater === "function" ? updater(prev) : updater;
      saveExpanded(next);
      return next;
    });
  }, []);

  const toggleExpanded = useCallback(
    (folderId) => {
      setExpandedPersist((prev) => {
        const next = new Set(prev);
        if (next.has(folderId)) next.delete(folderId);
        else next.add(folderId);
        return next;
      });
    },
    [setExpandedPersist]
  );

  const reloadFolders = useCallback(async () => {
    setLoadingFolders(true);
    try {
      const list = await api.folders.list();
      setFolders(list);
    } catch (e) {
      toast.error(e.message || "Could not load folders.");
    } finally {
      setLoadingFolders(false);
    }
  }, []);

  const reloadNotes = useCallback(async (folderId) => {
    setLoadingNotes(true);
    notesFolderRef.current = folderId ?? null;
    try {
      const list = await api.notes.list(folderId);
      setNotesByFolder((prev) => ({ ...prev, [folderId || "__root__"]: list }));
    } catch (e) {
      toast.error(e.message || "Could not load notes.");
    } finally {
      setLoadingNotes(false);
    }
  }, []);

  const reloadTags = useCallback(async () => {
    try {
      const list = await api.tags.list();
      setTags(list);
    } catch {
      /* silent */
    }
  }, []);

  const reloadRecents = useCallback(async () => {
    // Recent = last 5 non-deleted notes across the whole workspace.
    // We derive from GET /api/notes?folder_id=<something>? but that scopes
    // to one folder. Simplest: reuse GET /api/search with tags=[] would 400.
    // Instead, aggregate note lists we already know about, sorted by updated_at.
    try {
      const all = Object.values(notesByFolder).flat();
      const seen = new Map();
      for (const n of all) {
        if (!seen.has(n.id)) seen.set(n.id, n);
      }
      const arr = [...seen.values()].sort((a, b) =>
        (b.updated_at || "").localeCompare(a.updated_at || "")
      );
      setRecentNotes(arr.slice(0, 5));
    } catch {
      setRecentNotes([]);
    }
  }, [notesByFolder]);

  useEffect(() => {
    reloadFolders();
    reloadTags();
  }, [reloadFolders, reloadTags]);

  useEffect(() => {
    reloadNotes(selectedFolderId);
  }, [selectedFolderId, reloadNotes]);

  const notes = notesByFolder[selectedFolderId || "__root__"] || [];

  const setSelectedFolderId = useCallback((id) => {
    setSelectedFolderIdState(id);
    setSelectedTags([]); // switching folder clears tag filter
  }, []);

  const toggleTag = useCallback((name, additive = false) => {
    setSelectedTags((prev) => {
      const isActive = prev.includes(name);
      if (additive) {
        return isActive ? prev.filter((t) => t !== name) : [...prev, name];
      }
      // Non-additive click: if this is the only selected tag, deselect;
      // otherwise select ONLY this tag.
      if (isActive && prev.length === 1) return [];
      return [name];
    });
  }, []);

  const clearTags = useCallback(() => setSelectedTags([]), []);

  const createFolder = useCallback(
    async (name, parentId = null) => {
      try {
        const f = await api.folders.create({ name, parent_id: parentId });
        await reloadFolders();
        if (parentId) setExpandedPersist((p) => new Set([...p, parentId]));
        return f;
      } catch (e) {
        toast.error(e.message || "Could not create folder.");
        throw e;
      }
    },
    [reloadFolders, setExpandedPersist]
  );

  const renameFolder = useCallback(
    async (id, name) => {
      try {
        await api.folders.update(id, { name });
        await reloadFolders();
      } catch (e) {
        toast.error(e.message || "Could not rename folder.");
        throw e;
      }
    },
    [reloadFolders]
  );

  const moveFolder = useCallback(
    async (id, newParentId) => {
      try {
        await api.folders.update(id, { parent_id: newParentId });
        await reloadFolders();
      } catch (e) {
        toast.error(e.message || "Could not move folder.");
        throw e;
      }
    },
    [reloadFolders]
  );

  const deleteFolder = useCallback(
    async (id) => {
      try {
        await api.folders.remove(id);
        await reloadFolders();
        await reloadTags();
        if (selectedFolderId === id) setSelectedFolderIdState(null);
        setNotesByFolder({});
        reloadNotes(selectedFolderId === id ? null : selectedFolderId);
      } catch (e) {
        toast.error(e.message || "Could not delete folder.");
      }
    },
    [reloadFolders, reloadNotes, reloadTags, selectedFolderId]
  );

  const restoreFolder = useCallback(
    async (id) => {
      try {
        await api.folders.restore(id);
        await Promise.all([reloadFolders(), reloadTags()]);
        reloadNotes(selectedFolderId);
      } catch (e) {
        toast.error(e.message || "Could not restore folder.");
      }
    },
    [reloadFolders, reloadNotes, reloadTags, selectedFolderId]
  );

  const openNote = useCallback(async (id) => {
    if (!id) {
      setSelectedNoteId(null);
      setCurrentNote(null);
      return;
    }
    setSelectedNoteId(id);
    try {
      const n = await api.notes.get(id);
      setCurrentNote(n);
      setSaveState("idle");
    } catch (e) {
      toast.error(e.message || "Could not open note.");
      setCurrentNote(null);
    }
  }, []);

  const createNote = useCallback(
    async (folderId = null) => {
      try {
        const n = await api.notes.create({
          folder_id: folderId,
          title: "Untitled",
          body: "",
          tags: [],
        });
        await reloadNotes(folderId);
        setSelectedNoteId(n.id);
        setCurrentNote(n);
        setSaveState("idle");
        return n;
      } catch (e) {
        toast.error(e.message || "Could not create note.");
        throw e;
      }
    },
    [reloadNotes]
  );

  const updateNote = useCallback(
    async (id, patch, { silent = false } = {}) => {
      if (!silent) setSaveState("saving");
      try {
        const n = await api.notes.update(id, patch);
        setCurrentNote((prev) => (prev && prev.id === id ? { ...prev, ...n } : prev));
        // Update note list metadata in caches.
        setNotesByFolder((prev) => {
          const next = { ...prev };
          Object.keys(next).forEach((key) => {
            next[key] = next[key].map((row) =>
              row.id === id
                ? {
                    ...row,
                    title: n.title,
                    updated_at: n.updated_at,
                    folder_id: n.folder_id,
                    tags: n.tags,
                    snippet: (n.body || "").replace(/\s+/g, " ").trim().slice(0, 140),
                  }
                : row
            );
          });
          return next;
        });
        if (patch.folder_id !== undefined) {
          const dest = n.folder_id;
          await reloadNotes(dest);
          if ((selectedFolderId || null) !== (dest || null)) {
            await reloadNotes(selectedFolderId);
          }
        }
        if (patch.tags !== undefined) {
          reloadTags();
        }
        if (!silent) setSaveState("saved");
        return n;
      } catch (e) {
        if (!silent) setSaveState("error");
        throw e;
      }
    },
    [reloadNotes, reloadTags, selectedFolderId]
  );

  const deleteNote = useCallback(
    async (id) => {
      try {
        await api.notes.remove(id);
        if (selectedNoteId === id) {
          setSelectedNoteId(null);
          setCurrentNote(null);
        }
        setNotesByFolder((prev) => {
          const next = {};
          Object.entries(prev).forEach(([k, v]) => {
            next[k] = v.filter((n) => n.id !== id);
          });
          return next;
        });
        reloadTags();
      } catch (e) {
        toast.error(e.message || "Could not delete note.");
      }
    },
    [selectedNoteId, reloadTags]
  );

  const restoreNote = useCallback(
    async (id) => {
      try {
        const n = await api.notes.restore(id);
        await Promise.all([reloadNotes(n.folder_id), reloadTags()]);
        return n;
      } catch (e) {
        toast.error(e.message || "Could not restore note.");
      }
    },
    [reloadNotes, reloadTags]
  );

  const permanentDeleteNote = useCallback(async (id) => {
    try {
      await api.notes.permanentDelete(id);
    } catch (e) {
      toast.error(e.message || "Could not permanently delete note.");
    }
  }, []);

  const value = useMemo(
    () => ({
      folders,
      loadingFolders,
      notes,
      loadingNotes,
      selectedFolderId,
      setSelectedFolderId,
      selectedNoteId,
      currentNote,
      saveState,
      setSaveState,
      expanded,
      toggleExpanded,
      setExpanded: setExpandedPersist,
      reloadFolders,
      reloadNotes,
      createFolder,
      renameFolder,
      moveFolder,
      deleteFolder,
      restoreFolder,
      openNote,
      createNote,
      updateNote,
      deleteNote,
      restoreNote,
      permanentDeleteNote,
      tags,
      selectedTags,
      toggleTag,
      clearTags,
      reloadTags,
      recentNotes,
      reloadRecents,
    }),
    [
      folders,
      loadingFolders,
      notes,
      loadingNotes,
      selectedFolderId,
      setSelectedFolderId,
      selectedNoteId,
      currentNote,
      saveState,
      expanded,
      toggleExpanded,
      setExpandedPersist,
      reloadFolders,
      reloadNotes,
      createFolder,
      renameFolder,
      moveFolder,
      deleteFolder,
      restoreFolder,
      openNote,
      createNote,
      updateNote,
      deleteNote,
      restoreNote,
      permanentDeleteNote,
      tags,
      selectedTags,
      toggleTag,
      clearTags,
      reloadTags,
      recentNotes,
      reloadRecents,
    ]
  );

  return <WorkspaceContext.Provider value={value}>{children}</WorkspaceContext.Provider>;
}

export function useWorkspace() {
  const ctx = useContext(WorkspaceContext);
  if (!ctx) throw new Error("useWorkspace must be used inside <WorkspaceProvider>");
  return ctx;
}
