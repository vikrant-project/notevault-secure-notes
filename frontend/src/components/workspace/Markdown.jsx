import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import rehypeHighlight from "rehype-highlight";
import rehypeSanitize, { defaultSchema } from "rehype-sanitize";
import "highlight.js/styles/github.css";

const MdA = ({ node, ...props }) => (
  <a
    {...props}
    target="_blank"
    rel="noopener noreferrer"
    className="text-indigo-600 underline decoration-indigo-400/50 underline-offset-2 hover:text-indigo-700 dark:text-indigo-400"
  />
);
const MdH1 = ({ node, ...p }) => (
  <h1 {...p} className="mb-3 mt-6 text-2xl font-bold tracking-tight text-slate-900 dark:text-slate-50" />
);
const MdH2 = ({ node, ...p }) => (
  <h2 {...p} className="mb-2 mt-5 text-xl font-semibold tracking-tight text-slate-900 dark:text-slate-50" />
);
const MdH3 = ({ node, ...p }) => (
  <h3 {...p} className="mb-2 mt-4 text-base font-semibold text-slate-900 dark:text-slate-50" />
);
const MdP = ({ node, ...p }) => (
  <p {...p} className="my-2 leading-relaxed text-slate-700 dark:text-slate-200" />
);
const MdUl = ({ node, ...p }) => (
  <ul {...p} className="my-2 list-disc space-y-1 pl-6 text-slate-700 dark:text-slate-200" />
);
const MdOl = ({ node, ...p }) => (
  <ol {...p} className="my-2 list-decimal space-y-1 pl-6 text-slate-700 dark:text-slate-200" />
);
const MdLi = ({ node, ...p }) => <li {...p} />;
const MdCode = ({ node, inline, className, children, ...props }) => {
  if (inline) {
    return (
      <code
        className="rounded bg-slate-100 px-1 py-0.5 font-mono text-[0.85em] text-slate-800 dark:bg-slate-800 dark:text-slate-200"
        {...props}
      >
        {children}
      </code>
    );
  }
  return (
    <code className={className} {...props}>
      {children}
    </code>
  );
};
const MdPre = ({ node, ...p }) => (
  <pre
    {...p}
    className="my-3 overflow-x-auto rounded-lg border border-slate-200 bg-slate-50 p-3 text-[13px] leading-relaxed text-slate-800 dark:border-slate-800 dark:bg-slate-950/60 dark:text-slate-100"
  />
);
const MdBlockquote = ({ node, ...p }) => (
  <blockquote
    {...p}
    className="my-3 border-l-4 border-indigo-400 bg-indigo-50/60 px-4 py-2 text-slate-700 dark:border-indigo-600 dark:bg-indigo-950/30 dark:text-slate-200"
  />
);
const MdTable = ({ node, ...p }) => (
  <div className="my-3 overflow-x-auto">
    <table {...p} className="w-full border-collapse text-sm" />
  </div>
);
const MdTh = ({ node, ...p }) => (
  <th
    {...p}
    className="border-b border-slate-200 bg-slate-50 px-3 py-2 text-left font-semibold text-slate-800 dark:border-slate-800 dark:bg-slate-900 dark:text-slate-100"
  />
);
const MdTd = ({ node, ...p }) => (
  <td
    {...p}
    className="border-b border-slate-100 px-3 py-2 text-slate-700 dark:border-slate-800/70 dark:text-slate-200"
  />
);
const MdHr = ({ node, ...p }) => (
  <hr {...p} className="my-6 border-slate-200 dark:border-slate-800" />
);

const COMPONENTS = {
  a: MdA,
  h1: MdH1,
  h2: MdH2,
  h3: MdH3,
  p: MdP,
  ul: MdUl,
  ol: MdOl,
  li: MdLi,
  code: MdCode,
  pre: MdPre,
  blockquote: MdBlockquote,
  table: MdTable,
  th: MdTh,
  td: MdTd,
  hr: MdHr,
};

const REMARK_PLUGINS = [remarkGfm];
// BUG-07: sanitize downstream of GFM so raw HTML that slips into the tree
// is stripped before syntax highlighting runs. We also pass `skipHtml` on
// the renderer as a belt-and-suspenders — react-markdown's own HTML pass
// is disabled, and any remaining hast nodes are filtered through the
// GitHub-flavored default schema. Highlight classes are re-allowed so
// `rehype-highlight` output survives sanitization.
const SANITIZE_SCHEMA = {
  ...defaultSchema,
  attributes: {
    ...defaultSchema.attributes,
    code: [...(defaultSchema.attributes?.code || []), ["className", /^language-/, /^hljs/]],
    span: [...(defaultSchema.attributes?.span || []), ["className", /^hljs/]],
    a: [...(defaultSchema.attributes?.a || []), ["target"], ["rel"]],
  },
  protocols: {
    ...(defaultSchema.protocols || {}),
    href: ["http", "https", "mailto"],
    src: ["http", "https"],
  },
  clobberPrefix: "md-",
};
const REHYPE_PLUGINS = [
  [rehypeSanitize, SANITIZE_SCHEMA],
  [rehypeHighlight, { detect: true, ignoreMissing: true }],
];

export function Markdown({ children }) {
  return (
    <div
      className="prose-slate prose-sm max-w-none text-slate-800 dark:text-slate-100"
      data-testid="markdown-preview"
    >
      <ReactMarkdown
        remarkPlugins={REMARK_PLUGINS}
        rehypePlugins={REHYPE_PLUGINS}
        skipHtml
        components={COMPONENTS}
      >
        {children || ""}
      </ReactMarkdown>
    </div>
  );
}
