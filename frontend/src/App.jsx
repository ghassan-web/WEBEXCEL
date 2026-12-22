import { useState, useCallback } from "react";
import {
  BrowserRouter,
  Routes,
  Route,
  Navigate,
  useNavigate,
  useLocation,
  useSearchParams,
} from "react-router-dom";
import { MainLayout } from "./components/layout";
import { AuthProvider, useAuth } from "./context/AuthContext";
import ProtectedRoute, { AdminRoute } from "./components/common/ProtectedRoute";
import ModuleRedirect     from "./components/common/ModuleRedirect";
import IndoreLoader       from "./components/common/IndoreLoader";
import { hasExternalPortal } from "./utils/moduleNavigation";
import LoginPage          from "./pages/LoginPage";
import OverviewPage       from "./pages/OverviewPage";
import ComparePage        from "./pages/ComparePage";
import MappingRulesPage   from "./pages/MappingRulesPage";
import MasterPage         from "./pages/MasterPage";
import OSCLNPage          from "./pages/OSCLNPage";
import ActivityLogPage    from "./pages/ActivityLogPage";
import UserManagementPage from "./pages/UserManagementPage";
import UserGuidePage      from "./pages/UserGuidePage";

const KEY_TO_PATH = {
  overview: "/overview",
  upload: "/upload",
  master: "/master",
  oscln: "/oscln",
  registry: "/registry",
  library: "/registry",
  library_os: "/registry",
  library_infopack: "/registry",
  mapping: "/mapping",
  history: "/registry",
  users: "/users",
  guide: "/guide",
};

const PATH_TO_KEY = {
  "/overview": "overview",
  "/upload": "upload",
  "/master": "master",
  "/oscln": "oscln",
  "/registry": "registry",
  "/library": "registry",
  "/mapping": "mapping",
  "/history": "registry",
  "/users": "users",
  "/guide": "guide",
};

function RootRoute() {
  const { isAuthenticated, loading } = useAuth();
  const [searchParams] = useSearchParams();

  if (loading) {
    return <IndoreLoader fullScreen message="Memuat workspace..." />;
  }

  if (searchParams.has("token")) {
    return <Navigate to={`/login?${searchParams.toString()}`} replace />;
  }

  if (isAuthenticated) {
    return <Navigate to="/overview" replace />;
  }

  if (hasExternalPortal) {
    return <ModuleRedirect />;
  }

  return <Navigate to="/login" replace />;
}

function AuthenticatedShell() {
  const navigate = useNavigate();
  const location = useLocation();
  const [libTab, setLibTab] = useState("os");

  const activePage = PATH_TO_KEY[location.pathname] || "overview";

  const navigateTo = useCallback(
    (key) => {
      if (key === "library_os") setLibTab("os");
      else if (key === "library_infopack") setLibTab("infopack");
      navigate(KEY_TO_PATH[key] || "/overview");
    },
    [navigate]
  );

  return (
    <MainLayout activePage={activePage} onNavigate={navigateTo}>
      <Routes>
        <Route path="/overview" element={<OverviewPage onNavigate={navigateTo} />} />
        <Route path="/upload"   element={<ComparePage  onNavigate={navigateTo} />} />
        <Route path="/master"   element={<MasterPage />} />
        <Route path="/oscln"    element={<OSCLNPage />} />
        <Route path="/registry" element={<ActivityLogPage initialTab={libTab} />} />
        <Route path="/library"  element={<ActivityLogPage initialTab={libTab} />} />
        <Route path="/history"  element={<ActivityLogPage initialTab={libTab} />} />
        <Route path="/mapping"  element={<MappingRulesPage />} />
        <Route path="/guide"    element={<UserGuidePage onNavigate={navigateTo} />} />
        <Route
          path="/users"
          element={
            <AdminRoute>
              <UserManagementPage />
            </AdminRoute>
          }
        />
        <Route path="*" element={<Navigate to="/overview" replace />} />
      </Routes>
    </MainLayout>
  );
}

export default function App() {
  return (
    <BrowserRouter>
      <AuthProvider>
        <Routes>
          <Route path="/login" element={<LoginPage />} />
          <Route path="/" element={<RootRoute />} />
          <Route element={<ProtectedRoute />}>
            <Route path="/*" element={<AuthenticatedShell />} />
          </Route>
        </Routes>
      </AuthProvider>
    </BrowserRouter>
  );
}
