import { useNavigate } from "react-router-dom";
import { NavLink, Outlet } from "react-router-dom";
import { LogOut, LogOutIcon, Search, Trash2 } from "lucide-react";
import { useEffect, useState } from "react";
import { toast } from "sonner";
import { useAuth } from "@/context/AuthContext";
import { WorkspaceProvider } from "@/context/WorkspaceContext";
import { Wordmark } from "@/components/brand/Wordmark";
import { FolderTree } from "@/components/workspace/FolderTree";
import { TagList } from "@/components/workspace/TagList";
import { SearchPalette } from "@/components/workspace/SearchPalette";
import { api } from "@/lib/api";
import { Toaster } from "sonner";

function initials(name = "") {
  const parts = name.trim().split(/\s+/).filter(Boolean);
  if (!parts.length) return "•";
  if (parts.length === 1) return parts[0][0].toUpperCase();
  return (parts[0][0] + parts[parts.length - 1][0]).toUpperCase();
}

export default function AppShellLayout() {
  const { user, signOut } = useAuth();
  const navigate = useNavigate();
  const [paletteOpen, setPaletteOpen] = useState(false);
  const [loggingOutAll, setLoggingOutAll] = useState(false);

  function handleLogout() {
    signOut();
    navigate("/login", { replace: true });
  }

  async function handleLogoutAll() {
    // BUG-13 / DEEP-07: invalidate every session (all devices) by bumping
    // the user's token_version server-side. Local state is cleared the same
    // way as regular logout — the current token stops working on the next
    // authed request either way.
    if (loggingOutAll) return;
    setLoggingOutAll(true);
    try {
      await api.logoutAll();
      toast.success("Signed out on all devices.");
    } catch (err) {
      toast.error(
        err?.message ||
          "We couldn't sign you out everywhere. Please try again.",
      );
    } finally {
      setLoggingOutAll(false);
      // Clear local state regardless — even a partial success means our
      // token is now stale. signOut() is a no-op call to /api/auth/logout
      // which will 401 (SESSION_INVALIDATED) but swallows errors gracefully.
      signOut();
      navigate("/login", { replace: true });
    }
  }

  useEffect(() => {
    function onKey(e) {
      const isMod = e.metaKey || e.ctrlKey;
      if (isMod && (e.key === "k" || e.key === "K")) {
        e.preventDefault();
        setPaletteOpen(true);
        return;
      }
      if (e.key === "/") {
        const t = document.activeElement?.tagName;
        const editable = document.activeElement?.isContentEditable;
        if (t === "INPUT" || t === "TEXTAREA" || editable) return;
        e.preventDefault();
        setPaletteOpen(true);
      }
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  return (
    <WorkspaceProvider>
      <div className="min-h-screen bg-slate-50 dark:bg-slate-950" data-testid="app-shell">
        {/* Top bar */}
        <header
          className="fixed inset-x-0 top-0 z-40 flex h-14 items-center justify-between border-b border-slate-200 bg-white/85 px-4 backdrop-blur-md sm:px-6 dark:border-slate-800 dark:bg-slate-900/85"
          data-testid="top-bar"
        >
          <div className="flex items-center gap-3">
            <Wordmark size="md" />
            <button
              type="button"
              onClick={() => setPaletteOpen(true)}
              className="hidden h-9 w-[280px] items-center gap-2 rounded-lg border border-slate-200 bg-white px-3 text-sm text-slate-500 shadow-sm transition-colors hover:bg-slate-50 focus:outline-none focus:ring-2 focus:ring-indigo-500 focus:ring-offset-2 md:inline-flex dark:border-slate-800 dark:bg-slate-900 dark:text-slate-400 dark:hover:bg-slate-800"
              data-testid="topbar-search-trigger"
            >
              <Search size={14} className="text-slate-400" />
              <span className="flex-1 text-left">Search notes…</span>
              <kbd className="ml-auto rounded border border-slate-200 bg-slate-50 px-1 py-0.5 font-mono text-[10px] text-slate-500 dark:border-slate-800 dark:bg-slate-950">
                ⌘K
              </kbd>
            </button>
          </div>
          <div className="flex items-center gap-2 sm:gap-3">
            <div className="hidden items-center gap-2 rounded-full border border-slate-200 bg-white px-3 py-1 text-xs text-slate-600 sm:flex dark:border-slate-800 dark:bg-slate-900 dark:text-slate-300">
              <span className="flex h-6 w-6 items-center justify-center rounded-full bg-indigo-600 text-[10px] font-semibold text-white">
                {initials(user?.display_name)}
              </span>
              <span
                className="font-medium text-slate-800 dark:text-slate-100"
                data-testid="topbar-user-name"
              >
                {user?.display_name || "You"}
              </span>
              {user?.is_demo && (
                <span className="rounded-full bg-amber-100 px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wider text-amber-800 dark:bg-amber-950/60 dark:text-amber-300">
                  Demo
                </span>
              )}
            </div>
            <button
              type="button"
              onClick={handleLogoutAll}
              disabled={loggingOutAll}
              className="hidden sm:inline-flex h-9 items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 text-xs font-medium text-slate-600 shadow-sm transition-colors hover:bg-slate-50 hover:text-slate-900 focus:outline-none focus:ring-2 focus:ring-indigo-500 focus:ring-offset-2 disabled:cursor-not-allowed disabled:opacity-60 dark:border-slate-800 dark:bg-slate-900 dark:text-slate-300 dark:hover:bg-slate-800 dark:hover:text-slate-100"
              title="Sign out of every browser and device on this account."
              data-testid="logout-all-button"
            >
              <LogOutIcon size={13} />
              <span className="hidden lg:inline">
                {loggingOutAll ? "Signing out…" : "Log out all devices"}
              </span>
              <span className="lg:hidden">All</span>
            </button>
            <button
              type="button"
              onClick={handleLogout}
              className="inline-flex h-9 items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 text-sm font-medium text-slate-700 shadow-sm transition-colors hover:bg-slate-50 focus:outline-none focus:ring-2 focus:ring-indigo-500 focus:ring-offset-2 dark:border-slate-800 dark:bg-slate-900 dark:text-slate-200 dark:hover:bg-slate-800"
              data-testid="logout-button"
            >
              <LogOut size={14} />
              <span>Log out</span>
            </button>
          </div>
        </header>

        {/* Sidebar */}
        <aside
          className="fixed bottom-0 left-0 top-14 z-30 hidden w-[260px] flex-col border-r border-slate-200 bg-white/70 backdrop-blur-sm lg:flex dark:border-slate-800 dark:bg-slate-900/40"
          data-testid="sidebar"
        >
          <div className="flex-1 overflow-y-auto">
            <FolderTree />
            <TagList />
          </div>
          <div className="border-t border-slate-200 p-3 dark:border-slate-800">
            <NavLink
              to="/app/trash"
              end
              className={({ isActive }) =>
                `flex items-center gap-2 rounded-lg px-3 py-2 text-sm transition-colors ${
                  isActive
                    ? "bg-slate-900 text-white dark:bg-slate-100 dark:text-slate-900"
                    : "text-slate-600 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800"
                }`
              }
              data-testid="sidebar-trash-link"
            >
              <Trash2 size={16} />
              <span className="font-medium">Trash</span>
            </NavLink>
          </div>
        </aside>

        {/* Main content routed via Outlet */}
        <main className="pl-0 pt-14 lg:pl-[260px]" data-testid="main-canvas">
          <Outlet />
        </main>

        <SearchPalette open={paletteOpen} onClose={() => setPaletteOpen(false)} />

        <Toaster
          position="bottom-right"
          toastOptions={{
            classNames: {
              toast:
                "border border-slate-200 bg-white text-slate-900 shadow-md dark:border-slate-800 dark:bg-slate-900 dark:text-slate-100",
            },
          }}
        />
      </div>
    </WorkspaceProvider>
  );
}
