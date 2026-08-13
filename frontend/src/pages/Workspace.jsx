import { useEffect } from "react";
import { NoteList } from "@/components/workspace/NoteList";
import { TagSearchResults } from "@/components/workspace/TagSearchResults";
import { Editor } from "@/components/workspace/Editor";
import { useWorkspace } from "@/context/WorkspaceContext";

export default function WorkspacePage() {
  const { createNote, selectedFolderId, selectedTags } = useWorkspace();

  // "n" shortcut to create a new note in the current folder.
  useEffect(() => {
    function onKey(e) {
      if (e.key !== "n" && e.key !== "N") return;
      const t = document.activeElement?.tagName;
      const editable = document.activeElement?.isContentEditable;
      if (t === "INPUT" || t === "TEXTAREA" || editable) return;
      if (e.metaKey || e.ctrlKey || e.altKey) return;
      e.preventDefault();
      createNote(selectedFolderId).catch(() => {});
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [createNote, selectedFolderId]);

  const tagView = selectedTags.length > 0;

  return (
    <div className="flex min-h-[calc(100vh-3.5rem)]" data-testid="workspace-view">
      {tagView ? <TagSearchResults /> : <NoteList />}
      <Editor />
    </div>
  );
}
