"use client";

import { createContext, useContext, type ReactNode } from "react";

const EmbedQueryContext = createContext("");
const EmbedActiveContext = createContext(false);

export function AdminEmbedQueryProvider({
  query,
  children,
}: {
  query: string;
  children: ReactNode;
}) {
  return (
    <EmbedActiveContext.Provider value={true}>
      <EmbedQueryContext.Provider value={query}>{children}</EmbedQueryContext.Provider>
    </EmbedActiveContext.Provider>
  );
}

/** True when a page is mounted inside the dashboard shell instead of its own route. */
export function useIsAdminEmbedded(): boolean {
  return useContext(EmbedActiveContext);
}

/** Query string from an admin page embedded inside the dashboard shell (not in the browser URL). */
export function useAdminEmbedQuery(): string {
  return useContext(EmbedQueryContext);
}
