import { useCallback, useEffect, useState } from "react";
import { formatDistanceToNow } from "date-fns";
import {
  AlertCircle,
  Check,
  Copy,
  Link2,
  Loader2,
  Share2,
  ShieldOff,
  Trash2,
} from "lucide-react";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { toast } from "sonner";
import { api } from "@/lib/api";

function relTime(iso) {
  if (!iso) return "";
  try {
    return formatDistanceToNow(new Date(iso), { addSuffix: true });
  } catch {
    return "";
  }
}

const EXPIRIES = [
  { value: "24h", label: "24 hours" },
  { value: "7d", label: "7 days" },
  { value: "30d", label: "30 days" },
  { value: "never", label: "Never" },
];

function StatusPill({ status }) {
  const cls =
    status === "active"
      ? "bg-emerald-50 text-emerald-700 dark:bg-emerald-950/60 dark:text-emerald-300"
      : status === "expired"
        ? "bg-amber-50 text-amber-700 dark:bg-amber-950/60 dark:text-amber-300"
        : "bg-slate-100 text-slate-500 dark:bg-slate-800 dark:text-slate-400";
  const label =
    status === "active" ? "Active" : status === "expired" ? "Expired" : "Revoked";
  return (
    <span
      className={`inline-flex items-center rounded-full px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wider ${cls}`}
      data-testid={`share-status-${status}`}
    >
      {label}
    </span>
  );
}

async function copyToClipboard(text) {
  try {
    if (navigator?.clipboard?.writeText) {
      await navigator.clipboard.writeText(text);
      return true;
    }
  } catch {
    /* fall through */
  }
  try {
    const ta = document.createElement("textarea");
    ta.value = text;
    ta.style.position = "fixed";
    ta.style.opacity = "0";
    document.body.appendChild(ta);
    ta.focus();
    ta.select();
    const ok = document.execCommand("copy");
    document.body.removeChild(ta);
    return ok;
  } catch {
    return false;
  }
}

export function ShareModal({ open, onClose, noteId, noteTitle, onSharesChanged }) {
  const [shares, setShares] = useState([]);
  const [loading, setLoading] = useState(false);
  const [expiresIn, setExpiresIn] = useState("7d");
  const [creating, setCreating] = useState(false);
  const [newLink, setNewLink] = useState(null);
  const [copied, setCopied] = useState(false);

  const reload = useCallback(async () => {
    if (!noteId) return;
    setLoading(true);
    try {
      const list = await api.shares.listForNote(noteId);
      setShares(list);
    } catch (e) {
      toast.error(e.message || "Could not load share links.");
    } finally {
      setLoading(false);
    }
  }, [noteId]);

  useEffect(() => {
    if (open) {
      setNewLink(null);
      setCopied(false);
      reload();
    }
  }, [open, reload]);

  async function handleCreate() {
    if (creating) return;
    setCreating(true);
    try {
      const res = await api.shares.create(noteId, expiresIn);
      setNewLink(res);
      setCopied(false);
      await reload();
      onSharesChanged?.();
      toast.success("Share link created.");
    } catch (e) {
      toast.error(e.message || "Could not create link.");
    } finally {
      setCreating(false);
    }
  }

  async function handleCopy(text) {
    const ok = await copyToClipboard(text);
    if (ok) {
      setCopied(true);
      toast.success("Link copied to clipboard.");
      setTimeout(() => setCopied(false), 1800);
    } else {
      toast.error("Couldn't copy — select and copy manually.");
    }
  }

  async function handleRevoke(shareId) {
    if (!window.confirm("Revoke this link? Anyone with the URL will get a revoked message.")) {
      return;
    }
    try {
      await api.shares.revoke(shareId);
      await reload();
      onSharesChanged?.();
      toast.success("Link revoked.");
    } catch (e) {
      toast.error(e.message || "Could not revoke link.");
    }
  }

  return (
    <Dialog open={open} onOpenChange={(v) => (!v ? onClose() : null)}>
      <DialogContent className="max-w-lg" data-testid="share-modal">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2">
            <Share2 size={16} className="text-indigo-500" />
            Share this note
          </DialogTitle>
          <DialogDescription>
            Anyone with the link can read this note. Nothing else. You can revoke or expire it at any time.
          </DialogDescription>
        </DialogHeader>

        {/* Section 1 — create */}
        <section className="space-y-3 rounded-xl border border-slate-200 bg-slate-50/60 p-3 dark:border-slate-800 dark:bg-slate-900/40">
          <p className="text-xs font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400">
            Create a new link
          </p>
          <div className="flex items-center gap-2">
            <label
              htmlFor="share-expiry"
              className="text-xs font-medium text-slate-600 dark:text-slate-300"
            >
              Expires:
            </label>
            <select
              id="share-expiry"
              value={expiresIn}
              onChange={(e) => setExpiresIn(e.target.value)}
              className="h-8 flex-1 rounded-lg border border-slate-200 bg-white px-2 text-xs text-slate-800 focus:border-indigo-600 focus:outline-none focus:ring-2 focus:ring-indigo-500/20 dark:border-slate-800 dark:bg-slate-950 dark:text-slate-100"
              data-testid="share-expires-in-select"
            >
              {EXPIRIES.map((o) => (
                <option key={o.value} value={o.value}>
                  {o.label}
                </option>
              ))}
            </select>
            <button
              type="button"
              onClick={handleCreate}
              disabled={creating}
              className="inline-flex h-8 items-center gap-1.5 rounded-lg bg-indigo-600 px-3 text-xs font-medium text-white shadow-sm hover:bg-indigo-700 focus:outline-none focus:ring-2 focus:ring-indigo-500 focus:ring-offset-2 disabled:opacity-60"
              data-testid="share-create-button"
            >
              {creating ? <Loader2 size={12} className="animate-spin" /> : <Link2 size={12} />}
              Create link
            </button>
          </div>

          {newLink && (
            <div
              className="space-y-2 rounded-lg border border-emerald-200 bg-emerald-50 p-3 text-xs dark:border-emerald-900 dark:bg-emerald-950/40"
              data-testid="share-new-link-panel"
            >
              <div className="flex items-center gap-1.5 text-emerald-800 dark:text-emerald-200">
                <Check size={12} />
                <span className="font-semibold">Link created</span>
              </div>
              <div className="flex items-stretch gap-2">
                <input
                  readOnly
                  value={newLink.url}
                  onFocus={(e) => e.target.select()}
                  className="min-w-0 flex-1 rounded-md border border-emerald-200 bg-white px-2 py-1.5 font-mono text-[11px] text-slate-800 focus:outline-none dark:border-emerald-900 dark:bg-slate-950 dark:text-slate-100"
                  data-testid="share-new-link-input"
                />
                <button
                  type="button"
                  onClick={() => handleCopy(newLink.url)}
                  className="inline-flex items-center gap-1.5 rounded-md bg-slate-900 px-2.5 text-[11px] font-medium text-white hover:bg-slate-800 dark:bg-slate-100 dark:text-slate-900 dark:hover:bg-white"
                  data-testid="share-copy-button"
                >
                  {copied ? <Check size={11} /> : <Copy size={11} />}
                  {copied ? "Copied" : "Copy"}
                </button>
              </div>
              <p className="flex items-start gap-1 text-[11px] text-emerald-900/80 dark:text-emerald-200/80">
                <AlertCircle size={11} className="mt-0.5 shrink-0" />
                This link is shown once — you can still revoke it later, but the URL won't be shown again for security.
              </p>
            </div>
          )}
        </section>

        {/* Section 2 — existing */}
        <section className="space-y-2">
          <p className="text-xs font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400">
            Existing links
          </p>
          <div
            className="max-h-64 overflow-y-auto rounded-xl border border-slate-200 dark:border-slate-800"
            data-testid="share-list"
          >
            {loading ? (
              <p className="p-4 text-xs text-slate-400">Loading…</p>
            ) : shares.length === 0 ? (
              <p className="p-4 text-xs text-slate-500 dark:text-slate-400">
                No active share links yet.
              </p>
            ) : (
              <ul className="divide-y divide-slate-100 dark:divide-slate-800">
                {shares.map((s) => (
                  <li
                    key={s.id}
                    className={`flex items-center justify-between gap-3 px-3 py-2.5 ${
                      s.status !== "active" ? "opacity-70" : ""
                    }`}
                    data-testid={`share-row-${s.id}`}
                  >
                    <div className="min-w-0 flex-1">
                      <div className="flex items-center gap-2">
                        <StatusPill status={s.status} />
                        <span className="text-[11px] text-slate-500 dark:text-slate-400">
                          Created {relTime(s.created_at)}
                        </span>
                      </div>
                      <div className="mt-0.5 flex flex-wrap items-center gap-3 text-[11px] text-slate-500 dark:text-slate-400">
                        <span>
                          Expires:{" "}
                          <span className="font-medium text-slate-700 dark:text-slate-300">
                            {s.expires_at ? relTime(s.expires_at) : "Never"}
                          </span>
                        </span>
                        <span>
                          Views:{" "}
                          <span className="font-medium tabular-nums text-slate-700 dark:text-slate-300">
                            {s.access_count}
                          </span>
                        </span>
                      </div>
                    </div>
                    {s.status === "active" ? (
                      <button
                        type="button"
                        onClick={() => handleRevoke(s.id)}
                        className="inline-flex h-7 items-center gap-1 rounded-md border border-rose-200 bg-rose-50 px-2 text-[11px] font-medium text-rose-700 hover:bg-rose-100 dark:border-rose-900 dark:bg-rose-950/40 dark:text-rose-300"
                        data-testid={`share-revoke-${s.id}`}
                      >
                        <ShieldOff size={11} /> Revoke
                      </button>
                    ) : (
                      <span
                        className="inline-flex h-7 items-center gap-1 rounded-md px-2 text-[11px] text-slate-400"
                      >
                        <Trash2 size={11} /> Ended
                      </span>
                    )}
                  </li>
                ))}
              </ul>
            )}
          </div>
        </section>
      </DialogContent>
    </Dialog>
  );
}
