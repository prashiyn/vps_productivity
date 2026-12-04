"use client";

import { useQuery } from "@tanstack/react-query";
import { apiGet } from "@/lib/api";

export type Me = {
  authenticated: boolean;
  id?: string;
  email?: string;
  name?: string;
  picture?: string | null;
  role?: "admin" | "manager" | "member" | string;
};

export function isManagerRole(role?: string | null) {
  return role === "admin" || role === "manager";
}

export function useMe() {
  return useQuery({
    queryKey: ["me"],
    queryFn: async () => {
      try {
        return await apiGet<Me>("/api/auth/me");
      } catch {
        return { authenticated: false } as Me;
      }
    },
    staleTime: 30_000,
  });
}
