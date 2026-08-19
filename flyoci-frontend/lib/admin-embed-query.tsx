"use client";

import { createContext, useContext, type ReactNode } from "react";

const EmbedQueryContext = createContext("");

export function AdminEmbedQueryProvider({
  query,
  children,
}: {
  query: string;
  children: ReactNode;
}) {
  return <EmbedQueryContext.Provider value={query}>{children}</EmbedQueryContext.Provider>;
}

/** Query string from an admin page embedded inside the dashboard shell (not in the browser URL). */
export function useAdminEmbedQuery(): string {
  return useContext(EmbedQueryContext);
}
