import type { ReactNode } from "react";
import { Navigate, useLocation } from "react-router-dom";
import { useAuth } from "../../context/AuthContext";

export function RequireAuth({ children, curator = false }: { children: ReactNode; curator?: boolean }) {
  const { user, loading } = useAuth();
  const location = useLocation();
  if (loading) return <main className="auth-status" role="status">Проверяем вход…</main>;
  if (!user) return <Navigate to="/login" replace state={{ from: location.pathname + location.search }} />;
  if (curator && user.role !== "curator") return <Navigate to="/" replace />;
  return <>{children}</>;
}
