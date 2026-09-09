"use client";

import { useEffect, useRef, useState } from "react";
import { Check, ChevronDown, Search, X } from "lucide-react";

type SearchableMultiSelectOption = {
  id: number;
  label: string;
};

type SearchableMultiSelectProps = {
  options: SearchableMultiSelectOption[];
  selectedIds: number[];
  onChange: (ids: number[]) => void;
  placeholder?: string;
};

export function SearchableMultiSelect({
  options,
  selectedIds,
  onChange,
  placeholder = "Search services...",
}: SearchableMultiSelectProps) {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const containerRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const handlePointerDown = (event: PointerEvent) => {
      if (!containerRef.current?.contains(event.target as Node)) {
        setOpen(false);
      }
    };
    document.addEventListener("pointerdown", handlePointerDown);
    return () => document.removeEventListener("pointerdown", handlePointerDown);
  }, []);

  const selected = options.filter((option) => selectedIds.includes(option.id));
  const normalizedQuery = query.trim().toLowerCase();
  const filtered = options.filter((option) => option.label.toLowerCase().includes(normalizedQuery));

  const toggle = (id: number) => {
    onChange(selectedIds.includes(id) ? selectedIds.filter((value) => value !== id) : [...selectedIds, id]);
  };

  const remove = (id: number) => onChange(selectedIds.filter((value) => value !== id));

  return (
    <div ref={containerRef} className="relative mt-1">
      <button
        type="button"
        onClick={() => setOpen((value) => !value)}
        aria-expanded={open}
        className="flex min-h-[42px] w-full items-center justify-between gap-2 rounded-[8px] border border-[#D9E1EA] bg-white px-3 py-2 text-left text-[14px] text-[#102A43] outline-none transition hover:border-[#A8B8C8] focus:border-[#009877] focus:ring-2 focus:ring-[#009877]/15"
      >
        <span className={selected.length ? "flex flex-wrap gap-1" : "text-[#9AA8BC]"}>
          {selected.length ? `${selected.length} service${selected.length === 1 ? "" : "s"} selected` : "Select component services"}
        </span>
        <ChevronDown className={`h-4 w-4 shrink-0 text-[#627D98] transition ${open ? "rotate-180" : ""}`} />
      </button>

      {selected.length ? (
        <div className="mt-2 flex flex-wrap gap-1.5">
          {selected.map((option) => (
            <span key={option.id} className="inline-flex max-w-full items-center gap-1 rounded-full border border-[#BFE3D7] bg-[#F0FAF6] px-2 py-1 text-xs font-semibold text-[#006F57]">
              <span className="truncate">{option.label}</span>
              <button
                type="button"
                aria-label={`Remove ${option.label}`}
                onClick={() => remove(option.id)}
                className="shrink-0 rounded-full p-0.5 hover:bg-[#D7EEE6]"
              >
                <X className="h-3 w-3" />
              </button>
            </span>
          ))}
        </div>
      ) : null}

      {open ? (
        <div className="absolute z-30 mt-2 w-full overflow-hidden rounded-[8px] border border-[#D9E1EA] bg-white shadow-[0_12px_30px_rgba(16,42,67,0.14)]">
          <div className="border-b border-[#E5EAF0] p-2">
            <div className="flex items-center gap-2 rounded-[7px] border border-[#D9E1EA] px-2.5 focus-within:border-[#009877]">
              <Search className="h-4 w-4 shrink-0 text-[#829AB1]" />
              <input
                autoFocus
                value={query}
                onChange={(event) => setQuery(event.target.value)}
                placeholder={placeholder}
                className="min-w-0 flex-1 border-0 bg-transparent px-0 py-2 text-sm text-[#102A43] outline-none placeholder:text-[#9AA8BC]"
              />
              {query ? (
                <button type="button" aria-label="Clear search" onClick={() => setQuery("")} className="rounded p-0.5 text-[#829AB1] hover:bg-[#F5F7FA] hover:text-[#334E68]">
                  <X className="h-3.5 w-3.5" />
                </button>
              ) : null}
            </div>
          </div>
          <div className="max-h-56 overflow-y-auto p-1.5">
            {filtered.length ? (
              filtered.map((option) => {
                const isSelected = selectedIds.includes(option.id);
                return (
                  <button
                    key={option.id}
                    type="button"
                    onClick={() => toggle(option.id)}
                    className="flex w-full items-center gap-2 rounded-[6px] px-2.5 py-2 text-left text-sm text-[#334E68] hover:bg-[#F0FAF6]"
                  >
                    <span className={`flex h-4 w-4 shrink-0 items-center justify-center rounded border ${isSelected ? "border-[#009877] bg-[#009877] text-white" : "border-[#B8C6D4] bg-white"}`}>
                      {isSelected ? <Check className="h-3 w-3" /> : null}
                    </span>
                    <span className="truncate">{option.label}</span>
                  </button>
                );
              })
            ) : (
              <p className="px-2.5 py-4 text-center text-sm text-[#829AB1]">No services found.</p>
            )}
          </div>
        </div>
      ) : null}
    </div>
  );
}
