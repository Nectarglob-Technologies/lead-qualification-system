import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render } from "@testing-library/react";
import type { ReactElement } from "react";
import { MemoryRouter } from "react-router";

import { App } from "../App";
import { AuthProvider } from "../auth/AuthContext";
import { fromToken, saveSession } from "../auth/session";
import { token } from "./fixtures";

/** Renders the whole app at `route`, logged in as `role` (or logged out with role null). */
export function renderApp(route: string, role: string | null = "admin", ui: ReactElement = <App />) {
  if (role) saveSession(fromToken(token(role)));
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter initialEntries={[route]}>
        <AuthProvider>{ui}</AuthProvider>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}
