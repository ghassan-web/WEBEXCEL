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
<<<<<<< Updated upstream
import OverviewPage     from "./pages/OverviewPage";
import ComparePage      from "./pages/ComparePage";
import MappingRulesPage from "./pages/MappingRulesPage";
import MasterPage       from "./pages/MasterPage";
import OSCLNPage        from "./pages/OSCLNPage";
import ActivityLogPage    from "./pages/ActivityLogPage";
=======
import { AuthProvider, useAuth } from "./context/AuthContext";
import ProtectedRoute, { AdminRoute } from "./components/common/ProtectedRoute";
import IndoreLoader       from "./components/common/IndoreLoader";
import LoginPage          from "./pages/LoginPage";
import OverviewPage       from "./pages/OverviewPage";
import ComparePage        from "./pages/ComparePage";
import MappingRulesPage   from "./pages/MappingRulesPage";
import MasterPage         from "./pages/MasterPage";
import OSCLNPage          from "./pages/OSCLNPage";
import HistoryPage        from "./pages/HistoryPage";
import LibraryPage        from "./pages/LibraryPage";
>>>>>>> Stashed changes
import UserManagementPage from "./pages/UserManagementPage";
import UserGuidePage      from "./pages/UserGuidePage";

const KEY_TO_PATH = {
  overview: "/overview",
  upload: "/upload",
  master: "/master",
  oscln: "/oscln",
  library: "/library",
  library_os: "/library",
  library_infopack: "/library",
  mapping: "/mapping",
  history: "/history",
  users: "/users",
  guide: "/guide",
};

<<<<<<< Updated upstream
  const navigateTo = useCallback((key) => {
    if (key === "library_os") {
      setLibTab("os");
      setPage("registry");
    } else if (key === "library_infopack") {
      setLibTab("infopack");
      setPage("registry");
    } else {
      setPage(key);
    }
  }, []);

  function renderPage() {
    switch (page) {
      case "overview": return <OverviewPage     onNavigate={navigateTo} />;
      case "upload":   return <ComparePage      onNavigate={navigateTo} />;
      case "mapping":  return <MappingRulesPage />;
      case "master":   return <MasterPage />;
      case "oscln":    return <OSCLNPage />;
      case "registry": return <ActivityLogPage initialTab={libTab} />;
      case "users":    return <UserManagementPage />;
      case "guide":    return <UserGuidePage    onNavigate={navigateTo} />;
      default:         return <OverviewPage onNavigate={navigateTo} />;
    }
=======
const PATH_TO_KEY = {
  "/overview": "overview",
  "/upload": "upload",
  "/master": "master",
  "/oscln": "oscln",
  "/library": "library",
  "/mapping": "mapping",
  "/history": "history",
  "/users": "users",
  "/guide": "guide",
};

function RootRoute() {
  const { isAuthenticated, loading } = useAuth();
  const [searchParams] = useSearchParams();

  if (loading) {
    return <IndoreLoader fullScreen message="Memuat workspace..." />;
>>>>>>> Stashed changes
  }

  if (searchParams.has("token")) {
    return <Navigate to={`/login?${searchParams.toString()}`} replace />;
  }

  return <Navigate to={isAuthenticated ? "/overview" : "/login"} replace />;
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
        <Route path="/library"  element={<LibraryPage initialTab={libTab} />} />
        <Route path="/mapping"  element={<MappingRulesPage />} />
        <Route path="/history"  element={<HistoryPage />} />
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
