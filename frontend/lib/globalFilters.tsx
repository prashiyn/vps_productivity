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

export type DueScope = "all" | "unset" | "set" | "overdue";

export type GlobalFilters = {
  company: string;
  keyword: string;
  fromDate: string;
  toDate: string;
  mailboxes: string[];
  /** all | unassigned | assignee UUID */
  owner: string;
  due: DueScope;
};

export const EMPTY_FILTERS: GlobalFilters = {
  company: "",
  keyword: "",
  fromDate: "",
  toDate: "",
  mailboxes: [],
  owner: "all",
  due: "all",
};

function asOwnerScope(value: unknown): string {
  if (typeof value !== "string" || !value.trim()) return "all";
  const key = value.trim();
  if (key === "all" || key === "assigned") return "all";
  if (key === "unassigned") return "unassigned";
  // Assignee UUID (accept any non-empty token; API validates).
  return key;
}

function asDueScope(value: unknown): DueScope {
  return value === "unset" || value === "set" || value === "overdue" ? value : "all";
}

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
      owner: asOwnerScope(parsed.owner),
      due: asDueScope(parsed.due),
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
      f.mailboxes.length ||
      f.owner !== "all" ||
      f.due !== "all"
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
  if (f.owner !== "all") params.set("owner", f.owner);
  if (f.due !== "all") params.set("due", f.due);
}

export function filterQueryKey(f: GlobalFilters): string {
  return JSON.stringify({
    company: f.company.trim(),
    keyword: f.keyword.trim(),
    fromDate: f.fromDate,
    toDate: f.toDate,
    mailboxes: [...f.mailboxes].sort(),
    owner: f.owner,
    due: f.due,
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
