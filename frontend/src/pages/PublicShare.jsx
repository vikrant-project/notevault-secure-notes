import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { formatDistanceToNow } from "date-fns";
import { AlertCircle, ArrowRight } from "lucide-react";
import { api, ApiError } from "@/lib/api";
import { Markdown } from "@/components/workspace/Markdown";
import { Wordmark } from "@/components/brand/Wordmark";
import { TagChip } from "@/components/workspace/TagChip";

function relTime(iso) {
  if (!iso) return "";
  try {
    return formatDistanceToNow(new Date(iso), { addSuffix: true });
  } catch {
    return "";
  }
}

function useSetHeadTags(note) {
  useEffect(() => {
    if (!note) return;
    const title = note.title ? `${note.title} · NoteVault` : "Shared note · NoteVault";
    const prevTitle = document.title;
    document.title = title;

    // Ensure a meta robots noindex tag is present.
    let meta = document.querySelector('meta[name="robots"]');
    let created = false;
    if (!meta) {
      meta = document.createElement("meta");
      meta.setAttribute("name", "robots");
      document.head.appendChild(meta);
      created = true;
    }
    const prev = meta.getAttribute("content");
    meta.setAttribute("content", "noindex, nofollow");

    return () => {
      document.title = prevTitle;
      if (created) {
        meta.remove();
      } else if (prev !== null) {
        meta.setAttribute("content", prev);
      } else {
        meta.removeAttribute("content");
      }
    };
  }, [note]);
}

function ErrorState({ icon: Icon, title, body }) {
  return (
    <div
      className="flex min-h-screen flex-col items-center justify-center bg-slate-50 px-6 py-10 text-center"
      data-testid="public-share-error"
    >
      <div className="flex h-14 w-14 items-center justify-center rounded-2xl border border-slate-200 bg-white text-slate-500 shadow-sm">
        <Icon size={24} />
      </div>
      <h1
        className="mt-5 text-2xl font-semibold tracking-tight text-slate-900"
        data-testid="public-share-error-title"
      >
        {title}
      </h1>
      <p className="mt-2 max-w-md text-sm text-slate-500">{body}</p>
      <Link
        to="/"
        className="mt-6 text-sm font-medium text-indigo-600 hover:text-indigo-700"
        data-testid="public-share-error-home-link"
      >
        Go to NoteVault →
      </Link>
    </div>
  );
}

export default function PublicSharePage() {
  const { token } = useParams();
  const [state, setState] = useState({ status: "loading" });

  useEffect(() => {
    let alive = true;
    (async () => {
      try {
        const data = await api.shares.publicRead(token);
        if (alive) setState({ status: "ok", data });
      } catch (e) {
        if (!alive) return;
        if (e instanceof ApiError) {
          setState({ status: "error", httpStatus: e.status, code: e.code });
        } else {
          setState({ status: "error", httpStatus: 0 });
        }
      }
    })();
    return () => {
      alive = false;
    };
  }, [token]);

  useSetHeadTags(state.status === "ok" ? state.data.note : null);

  if (state.status === "loading") {
    return (
      <div
        className="flex min-h-screen items-center justify-center bg-slate-50 text-sm text-slate-500"
        data-testid="public-share-loading"
      >
        Loading…
      </div>
    );
  }

  if (state.status === "error") {
    // BUG-11: the backend now returns a uniform 404 for every invalid state
    // (missing / revoked / expired / note-in-trash), so we render the same
    // generic message client-side. This prevents an unauth caller from using
    // the frontend copy to distinguish "expired" from "revoked".
    if (state.httpStatus === 404) {
      return (
        <ErrorState
          icon={AlertCircle}
          title="This shared note isn't available."
          body="The link may be incorrect, or it may have been revoked or expired. If someone sent it to you, ask them to share it again."
        />
      );
    }
    return (
      <ErrorState
        icon={AlertCircle}
        title="Something went wrong."
        body="We couldn't load this shared note. Please try again in a moment."
      />
    );
  }

  const { note, owner_display_name: owner } = state.data;

  return (
    <div className="min-h-screen bg-slate-50" data-testid="public-share-page">
      <header className="flex items-center justify-center px-4 pt-8">
        <Link to="/" className="opacity-80 transition-opacity hover:opacity-100">
          <Wordmark size="sm" />
        </Link>
      </header>

      <main className="mx-auto max-w-[720px] px-6 py-10">
        <article className="rounded-2xl border border-slate-200 bg-white p-8 shadow-sm sm:p-10">
          <h1
            className="text-3xl font-bold leading-tight tracking-tight text-slate-900 sm:text-4xl"
            data-testid="public-share-title"
          >
            {note.title || "Untitled"}
          </h1>
          {(note.tags || []).length > 0 && (
            <div className="mt-3 flex flex-wrap gap-1.5" data-testid="public-share-tags">
              {note.tags.map((t) => (
                <TagChip key={t} label={t} size="xs" />
              ))}
            </div>
          )}
          <p
            className="mt-4 text-xs uppercase tracking-wider text-slate-500"
            data-testid="public-share-meta"
          >
            Updated {relTime(note.updated_at)} by{" "}
            <span className="font-medium text-slate-700">{owner}</span>
          </p>

          <hr className="my-6 border-slate-200" />

          <div className="markdown-body" data-testid="public-share-body">
            <Markdown>{note.body || ""}</Markdown>
          </div>
        </article>

        <p
          className="mt-6 text-center text-xs text-slate-400"
          data-testid="public-share-footer"
        >
          Shared via{" "}
          <span className="font-semibold text-slate-500">NoteVault</span> —{" "}
          <Link
            to="/signup"
            className="font-medium text-indigo-600 hover:text-indigo-700"
            data-testid="public-share-signup-link"
          >
            Start your own vault
            <ArrowRight size={10} className="ml-0.5 inline" />
          </Link>
        </p>
      </main>
    </div>
  );
}
