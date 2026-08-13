import { Lock, Search, Tags, Share2 } from "lucide-react";
import { Wordmark } from "@/components/brand/Wordmark";

const FEATURES = [
  { icon: Lock, label: "Private by default" },
  { icon: Search, label: "Fast full-text search" },
  { icon: Tags, label: "Tags & nested folders" },
  { icon: Share2, label: "View-only share links" },
];

export function AuthHero() {
  return (
    <div className="relative hidden overflow-hidden bg-slate-950 text-slate-100 lg:flex lg:w-1/2 lg:flex-col lg:justify-between lg:p-12">
      <div className="pointer-events-none absolute inset-0 indigo-glow" aria-hidden="true" />
      <div
        className="pointer-events-none absolute inset-0 grid-pattern opacity-40"
        aria-hidden="true"
      />
      <div className="pointer-events-none absolute -bottom-24 -right-24 h-72 w-72 rounded-full bg-indigo-600/20 blur-3xl" />

      <div className="relative z-10">
        <Wordmark size="lg" tone="light" />
      </div>

      <div className="relative z-10 max-w-md space-y-8">
        <div className="space-y-3">
          <p className="text-xs font-semibold uppercase tracking-widest text-indigo-300/90">
            Private notes, organized.
          </p>
          <h1 className="text-3xl font-bold leading-tight tracking-tight text-white sm:text-4xl">
            A calm vault for thoughts, docs, and the ideas you actually finish.
          </h1>
          <p className="text-sm leading-relaxed text-slate-400">
            Markdown-first. Nested folders. Tags. Search everything. Share
            single notes with a revocable link.
          </p>
        </div>

        <div className="rounded-2xl border border-slate-800/80 bg-slate-900/50 p-5 shadow-2xl shadow-black/40 backdrop-blur">
          <div className="mb-3 flex items-center gap-2 text-xs text-slate-500">
            <span className="h-2 w-2 rounded-full bg-rose-500/70" />
            <span className="h-2 w-2 rounded-full bg-amber-500/70" />
            <span className="h-2 w-2 rounded-full bg-emerald-500/70" />
            <span className="ml-2 truncate">roadmap.md</span>
          </div>
          <pre className="whitespace-pre-wrap break-words text-[13px] leading-relaxed text-slate-300">
{`# Q1 roadmap

- [x] Ship auth + shell
- [ ] Nested folders (max depth 5)
- [ ] Markdown editor + live preview
- [ ] Tag index & full-text search
- [ ] Revocable share links`}
          </pre>
        </div>

        <ul className="grid grid-cols-2 gap-3">
          {FEATURES.map(({ icon: Icon, label }) => (
            <li
              key={label}
              className="flex items-center gap-2 rounded-lg border border-slate-800/60 bg-slate-900/40 px-3 py-2 text-xs text-slate-300"
            >
              <Icon size={14} className="text-indigo-400" />
              <span>{label}</span>
            </li>
          ))}
        </ul>
      </div>

      <div className="relative z-10 text-xs text-slate-500">
        <span className="inline-flex items-center gap-2">
          <span className="h-1.5 w-1.5 rounded-full bg-emerald-400" />
          FARM stack · JWT auth · Mongo-backed
        </span>
      </div>
    </div>
  );
}
