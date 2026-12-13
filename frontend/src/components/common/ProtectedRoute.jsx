import { Outlet, Navigate, useLocation } from "react-router-dom";
import { useAuth } from "../../context/AuthContext";
import ModuleRedirect from "./ModuleRedirect";
import IndoreLoader from "./IndoreLoader";

/**
 * Guard untuk seluruh halaman workspace terautentikasi.
 */
export default function ProtectedRoute() {
  const { isAuthenticated, loading } = useAuth();
  const location = useLocation();

  if (loading) {
    return <IndoreLoader fullScreen message="Memverifikasi sesi workspace..." />;
  }

  if (!isAuthenticated) {
    if (new URLSearchParams(location.search).has("token")) {
      return <Navigate to={`/login${location.search}`} replace />;
    }
    return <ModuleRedirect />;
  }

  return <Outlet />;
}

/**
 * Guard khusus role ADMIN (RBAC) — non-admin diarahkan kembali ke /overview.
 */
export function AdminRoute({ children }) {
  const { isAdmin, loading } = useAuth();
  if (loading) {
    return <IndoreLoader fullScreen message="Memeriksa hak akses..." />;
  }
  if (!isAdmin) {
    return <Navigate to="/overview" replace />;
  }
  return children || <Outlet />;
}
