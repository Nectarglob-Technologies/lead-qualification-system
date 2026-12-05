import type { ReactNode } from "react";
import { Navigate, useLocation } from "react-router";

import type { Role } from "../api/types";
import { useAuth } from "./AuthContext";
import { canUse } from "./roles";

/** Shows `children` only to a logged-in user with one of `roles`; otherwise login or a notice. */
export function RequireAuth({ roles, children }: { roles?: readonly Role[]; children: ReactNode }) {
  const { user } = useAuth();
  const location = useLocation();
  if (!user) {
    return <Navigate to="/login" replace state={{ from: location.pathname + location.search }} />;
  }
  if (roles && !canUse(user.role, roles)) {
    return (
      <div className="page">
        <h1>Not available</h1>
        <p className="muted">This screen is for {roles.join(" and ")} accounts.</p>
      </div>
    );
  }
  return <>{children}</>;
}
