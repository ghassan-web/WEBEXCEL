import { useEffect, useRef, useState } from "react";
import { MagnifyingGlassIcon, XMarkIcon } from "@heroicons/react/24/outline";

const badge = "shrink-0 rounded-full border border-[var(--color-brand-line)] bg-[var(--color-brand-soft)] px-2 py-0.5 font-mono text-xs font-semibold text-[var(--color-brand)]";

export default function SearchableCodeSelect({ id, options, value, onChange, disabled, placeholder, clearLabel }) {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [activeIndex, setActiveIndex] = useState(-1);
  const activeOption = useRef(null);
  const selected = options.find((option) => option.code === value);
  const words = query.trim().toLowerCase().split(/\s+/).filter(Boolean);
  const filtered = options.filter((option) => {
    const search = [option.code, option.name, option.alias].join(" ").toLowerCase();
    return words.every((word) => search.includes(word));
  });
  const choices = clearLabel && !words.length ? [{ code: "", name: clearLabel }, ...filtered] : filtered;
  const expanded = open && !disabled;
  const listId = id + "-options";

  useEffect(() => {
    if (expanded) activeOption.current?.scrollIntoView({ block: "nearest" });
  }, [activeIndex, expanded]);

  function close() {
    setOpen(false);
    setQuery("");
    setActiveIndex(-1);
  }

  function select(code) {
    onChange(code);
    close();
  }

  function onKeyDown(event) {
    if (event.key === "Escape" && expanded) {
      event.stopPropagation();
      close();
    } else if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      setOpen(true);
      if (!choices.length) return;
      const step = event.key === "ArrowDown" ? 1 : -1;
      setActiveIndex((index) => index < 0
        ? (step > 0 ? 0 : choices.length - 1)
        : Math.min(choices.length - 1, Math.max(0, index + step)));
    } else if (event.key === "Enter" && expanded) {
      event.preventDefault();
      if (choices[activeIndex]) select(choices[activeIndex].code);
    }
  }

  return (
    <div className="relative" onBlur={(event) => {
      if (!event.currentTarget.contains(event.relatedTarget)) close();
    }}>
      <div className="flex min-h-9 items-center gap-2 rounded-[var(--radius-control)] border border-[var(--color-line)] bg-[var(--color-surface)] px-3 focus-within:border-[var(--color-brand)] focus-within:ring-2 focus-within:ring-[var(--color-brand)]/20">
        <MagnifyingGlassIcon className="h-4 w-4 shrink-0 text-[var(--color-ink-muted)]" aria-hidden="true" />
        {value && <span className={badge}>{value}</span>}
        <input
          id={id}
          type="text"
          role="combobox"
          autoComplete="off"
          aria-autocomplete="list"
          aria-expanded={expanded}
          aria-controls={expanded ? listId : undefined}
          aria-activedescendant={expanded && choices[activeIndex] ? listId + "-" + activeIndex : undefined}
          disabled={disabled}
          value={expanded ? query : (selected?.name || value)}
          placeholder={expanded && selected ? selected.name : placeholder}
          onFocus={() => setOpen(true)}
          onClick={() => setOpen(true)}
          onChange={(event) => {
            setQuery(event.target.value);
            setActiveIndex(-1);
            setOpen(true);
          }}
          onKeyDown={onKeyDown}
          className="min-w-0 flex-1 bg-transparent py-2 text-xs text-[var(--color-ink)] outline-none"
        />
        {value && <button
          type="button"
          disabled={disabled}
          aria-label="Kosongkan pilihan"
          title="Kosongkan pilihan"
          onClick={() => select("")}
          className="shrink-0 text-[var(--color-ink-muted)] hover:text-[var(--color-danger)]"
        >
          <XMarkIcon className="h-4 w-4" aria-hidden="true" />
        </button>}
      </div>
      {expanded && (
        <div id={listId} role="listbox" aria-labelledby={id} className="absolute inset-x-0 top-full z-50 mt-1 max-h-60 overflow-y-auto rounded-[var(--radius-surface)] border border-[var(--color-line)] bg-[var(--color-surface)] p-1 shadow-[var(--shadow-overlay)]">
          {!choices.length && <div role="status" className="p-3 text-center text-xs text-[var(--color-ink-muted)]">Tidak ada hasil.</div>}
          {choices.map((option, index) => (
            <div
              key={option.code}
              id={listId + "-" + index}
              role="option"
              aria-selected={option.code === value}
              ref={index === activeIndex ? activeOption : null}
              onMouseDown={(event) => event.preventDefault()}
              onClick={() => select(option.code)}
              className={"flex cursor-pointer items-center gap-2 rounded-[var(--radius-control)] px-3 py-2 text-xs " +
                (index === activeIndex || option.code === value ? "bg-[var(--color-brand-soft)]" : "hover:bg-[var(--color-surface-sunken)]")}
            >
              {option.code && <span className={badge}>{option.code}</span>}
              <span className="min-w-0 break-words">{option.name}</span>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
