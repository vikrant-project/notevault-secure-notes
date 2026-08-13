import { Navigate } from "react-router-dom";
import { useAuth } from "@/context/AuthContext";

export function RootRedirect() {
  const { status } = useAuth();
  if (status === "loading") {
    return (
      <div
        className="flex min-h-screen items-center justify-center bg-slate-50 dark:bg-slate-950"
        data-testid="root-loading"
      >
        <div className="flex items-center gap-3 text-slate-500 dark:text-slate-400">
          <div className="h-4 w-4 animate-spin rounded-full border-2 border-slate-300 border-t-indigo-600" />
          <span className="text-sm">Loading NoteVault…</span>
        </div>
      </div>
    );
  }
  return <Navigate to={status === "authenticated" ? "/app" : "/login"} replace />;
}
