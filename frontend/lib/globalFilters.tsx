"use client";

/** Persisted workspace-wide list filters (Work / Triage / My Work). */
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react";

const STORAGE_KEY = "wct.globalFilters";

export type GlobalFilters = {
  company: string;
  keyword: string;
  fromDate: string;
  toDate: string;
  mailboxes: string[];
};

export const EMPTY_FILTERS: GlobalFilters = {
  company: "",
  keyword: "",
  fromDate: "",
  toDate: "",
  mailboxes: [],
};

function loadFilters(): GlobalFilters {
  if (typeof window === "undefined") return EMPTY_FILTERS;
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY);
    if (!raw) return EMPTY_FILTERS;
    const parsed = JSON.parse(raw) as Partial<GlobalFilters>;
    return {
      company: typeof parsed.company === "string" ? parsed.company : "",
      keyword: typeof parsed.keyword === "string" ? parsed.keyword : "",
      fromDate: typeof parsed.fromDate === "string" ? parsed.fromDate : "",
      toDate: typeof parsed.toDate === "string" ? parsed.toDate : "",
      mailboxes: Array.isArray(parsed.mailboxes)
        ? parsed.mailboxes.filter((m): m is string => typeof m === "string")
        : [],
    };
  } catch {
    return EMPTY_FILTERS;
  }
}

export function filtersActive(f: GlobalFilters): boolean {
  return Boolean(
    f.company.trim() ||
      f.keyword.trim() ||
      f.fromDate ||
      f.toDate ||
      f.mailboxes.length
  );
}

/** Append active workspace filters to a URLSearchParams / query string builder. */
export function appendFilterParams(params: URLSearchParams, f: GlobalFilters): void {
  if (f.company.trim()) params.set("company", f.company.trim());
  if (f.keyword.trim()) params.set("keyword", f.keyword.trim());
  if (f.fromDate) params.set("from_date", f.fromDate);
  if (f.toDate) params.set("to_date", f.toDate);
  for (const m of f.mailboxes) {
    if (m) params.append("mailbox", m);
  }
}

export function filterQueryKey(f: GlobalFilters): string {
  return JSON.stringify({
    company: f.company.trim(),
    keyword: f.keyword.trim(),
    fromDate: f.fromDate,
    toDate: f.toDate,
    mailboxes: [...f.mailboxes].sort(),
  });
}

type Ctx = {
  filters: GlobalFilters;
  setFilters: (next: GlobalFilters | ((prev: GlobalFilters) => GlobalFilters)) => void;
  clearFilters: () => void;
  active: boolean;
};

const GlobalFiltersContext = createContext<Ctx | null>(null);

export function GlobalFiltersProvider({ children }: { children: ReactNode }) {
  const [filters, setFiltersState] = useState<GlobalFilters>(EMPTY_FILTERS);
  const [hydrated, setHydrated] = useState(false);

  useEffect(() => {
    setFiltersState(loadFilters());
    setHydrated(true);
  }, []);

  const setFilters = useCallback(
    (next: GlobalFilters | ((prev: GlobalFilters) => GlobalFilters)) => {
      setFiltersState((prev) => {
        const value = typeof next === "function" ? next(prev) : next;
        if (typeof window !== "undefined") {
          window.localStorage.setItem(STORAGE_KEY, JSON.stringify(value));
        }
        return value;
      });
    },
    []
  );

  const clearFilters = useCallback(() => {
    setFilters(EMPTY_FILTERS);
  }, [setFilters]);

  const value = useMemo(
    () => ({
      filters: hydrated ? filters : EMPTY_FILTERS,
      setFilters,
      clearFilters,
      active: hydrated && filtersActive(filters),
    }),
    [filters, hydrated, setFilters, clearFilters]
  );

  return (
    <GlobalFiltersContext.Provider value={value}>{children}</GlobalFiltersContext.Provider>
  );
}

export function useGlobalFilters(): Ctx {
  const ctx = useContext(GlobalFiltersContext);
  if (!ctx) {
    throw new Error("useGlobalFilters must be used within GlobalFiltersProvider");
  }
  return ctx;
}
