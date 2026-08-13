import { useEffect, useMemo, useRef, useState } from "react";
import { TagChip } from "@/components/workspace/TagChip";

const MAX_TAGS = 10;
const TAG_RE = /^[a-z0-9](?:[a-z0-9_-]{0,28}[a-z0-9])?$/;

function normalize(t) {
  return (t || "").trim().toLowerCase();
}

function isValid(t) {
  return TAG_RE.test(t);
}

export function TagInput({ value = [], onChange, suggestions = [] }) {
  const [input, setInput] = useState("");
  const [error, setError] = useState("");
  const [showList, setShowList] = useState(false);
  const [cursor, setCursor] = useState(0);
  const inputRef = useRef(null);

  const filtered = useMemo(() => {
    const prefix = normalize(input);
    if (!prefix) return [];
    const existing = new Set(value);
    return suggestions
      .filter((s) => s.name.startsWith(prefix) && !existing.has(s.name))
      .slice(0, 6);
  }, [input, suggestions, value]);

  useEffect(() => {
    setCursor(0);
  }, [filtered.length]);

  function addTag(rawOrObj) {
    const raw = typeof rawOrObj === "string" ? rawOrObj : rawOrObj?.name;
    const n = normalize(raw);
    if (!n) return;
    if (!isValid(n)) {
      setError(
        "Use lowercase letters, digits, dashes or underscores; must start and end with a letter or digit."
      );
      return;
    }
    if (value.includes(n)) {
      setInput("");
      setError("");
      return;
    }
    if (value.length >= MAX_TAGS) {
      setError(`Max ${MAX_TAGS} tags per note.`);
      return;
    }
    onChange([...value, n]);
    setInput("");
    setError("");
  }

  function onKeyDown(e) {
    if (e.key === "Enter") {
      e.preventDefault();
      if (filtered.length && showList && cursor >= 0 && cursor < filtered.length) {
        addTag(filtered[cursor]);
      } else {
        addTag(input);
      }
    } else if (e.key === ",") {
      e.preventDefault();
      addTag(input);
    } else if (e.key === "Backspace") {
      if (!input && value.length) {
        onChange(value.slice(0, -1));
      }
    } else if (e.key === "ArrowDown") {
      if (filtered.length) {
        e.preventDefault();
        setCursor((c) => Math.min(c + 1, filtered.length - 1));
      }
    } else if (e.key === "ArrowUp") {
      if (filtered.length) {
        e.preventDefault();
        setCursor((c) => Math.max(c - 1, 0));
      }
    } else if (e.key === "Escape") {
      setShowList(false);
    }
  }

  function removeTag(t) {
    onChange(value.filter((x) => x !== t));
  }

  const disabled = value.length >= MAX_TAGS;

  return (
    <div className="relative" data-testid="tag-input">
      <div className="flex flex-wrap items-center gap-1.5 rounded-lg border border-transparent bg-transparent px-1 py-1 focus-within:border-slate-200 focus-within:bg-white dark:focus-within:border-slate-800 dark:focus-within:bg-slate-900/60">
        {value.map((t) => (
          <TagChip key={t} label={t} onRemove={removeTag} />
        ))}
        <input
          ref={inputRef}
          value={input}
          onChange={(e) => {
            setInput(e.target.value);
            setError("");
            setShowList(true);
          }}
          onFocus={() => setShowList(true)}
          onBlur={() => setTimeout(() => setShowList(false), 120)}
          onKeyDown={onKeyDown}
          placeholder={
            value.length === 0
              ? "Add tags — press Enter or comma"
              : disabled
                ? ""
                : "Add tag"
          }
          disabled={disabled}
          className="min-w-[8ch] flex-1 bg-transparent px-1 py-0.5 text-xs text-slate-800 placeholder:text-slate-400 focus:outline-none disabled:cursor-not-allowed dark:text-slate-100"
          data-testid="tag-input-field"
        />
        <span
          className="ml-auto text-[10px] font-medium tabular-nums text-slate-400"
          data-testid="tag-input-counter"
        >
          {value.length}/{MAX_TAGS}
        </span>
      </div>
      {error && (
        <p
          className="mt-1 px-1 text-[11px] text-rose-600 dark:text-rose-400"
          data-testid="tag-input-error"
          role="alert"
        >
          {error}
        </p>
      )}
      {showList && filtered.length > 0 && (
        <div
          className="absolute z-30 mt-1 w-64 overflow-hidden rounded-lg border border-slate-200 bg-white shadow-lg dark:border-slate-800 dark:bg-slate-900"
          data-testid="tag-input-suggestions"
        >
          {filtered.map((s, i) => (
            <button
              type="button"
              key={s.name}
              onMouseDown={(e) => {
                e.preventDefault();
                addTag(s);
              }}
              onMouseEnter={() => setCursor(i)}
              className={`flex w-full items-center justify-between gap-2 px-3 py-1.5 text-left text-xs transition-colors ${
                cursor === i
                  ? "bg-indigo-50 text-indigo-900 dark:bg-indigo-950/60 dark:text-indigo-100"
                  : "text-slate-700 hover:bg-slate-50 dark:text-slate-200 dark:hover:bg-slate-800/70"
              }`}
              data-testid={`tag-suggestion-${s.name}`}
            >
              <span className="truncate">{s.name}</span>
              <span className="text-[10px] tabular-nums text-slate-400">
                {s.count}
              </span>
            </button>
          ))}
        </div>
      )}
    </div>
  );
}
