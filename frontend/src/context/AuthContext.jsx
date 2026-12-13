import { createContext, useContext, useState, useEffect, useCallback } from "react";
import {
  checkBackendHealth,
  getAuthProfile,
  loginUser,
  logoutUser,
  startExternalSession,
} from "../services/api";

const AuthContext = createContext(null);

export function AuthProvider({ children }) {
  const [incomingTokenOnLoad] = useState(() =>
    new URLSearchParams(window.location.search).has("token")
  );
  const [user, setUser] = useState(null);
  const [loading, setLoading] = useState(true);
  const [serverOnline, setServerOnline] = useState(null);

  const checkHealth = useCallback(async () => {
    try {
      const health = await checkBackendHealth();
      setServerOnline(health.online);
      return health.online;
    } catch {
      setServerOnline(false);
      return false;
    }
  }, []);

  useEffect(() => {
    let isMounted = true;

    async function verifyAuthAndServer() {
      setLoading(true);
      // Hapus legacy token dari localStorage jika pernah ada
      localStorage.removeItem("indore_auth_token");
      localStorage.removeItem("indore_refresh_token");

      const isOnline = await checkHealth();
      if (!isMounted) return;

      if (!isOnline) {
        setUser(null);
        setLoading(false);
        return;
      }

      // Jika masuk dari Portal Utama membawa ?token=..., biarkan LoginPage yang menukar token.
      if (incomingTokenOnLoad) {
        setLoading(false);
        return;
      }

      try {
        const res = await getAuthProfile();
        if (isMounted) setUser(res?.data || null);
      } catch {
        if (isMounted) setUser(null);
      }

      if (isMounted) setLoading(false);
    }

    verifyAuthAndServer();
    return () => {
      isMounted = false;
    };
  }, [checkHealth, incomingTokenOnLoad]);

  const login = useCallback(
    async (usernameOrEmail, password, externalToken = "") => {
      const isOnline = await checkHealth();
      if (!isOnline) {
        throw new Error("Server backend sedang tidak tersedia. Pastikan layanan berjalan.");
      }

      if (externalToken) {
        await logoutUser().catch(() => {});
        setUser(null);
        try {
          await startExternalSession(externalToken);
        } catch {
          throw new Error(
            "Link login dari portal tidak valid atau sudah kedaluwarsa. Silakan login kembali."
          );
        }
      } else {
        await loginUser(usernameOrEmail, password);
      }

      const res = await getAuthProfile();
      const profile = res?.data;
      if (!profile?.id || !profile?.username) {
        throw new Error("Verifikasi sesi gagal. Silakan login kembali.");
      }
      setUser(profile);
      setServerOnline(true);
      return { user: profile };
    },
    [checkHealth]
  );

  const logout = useCallback(async () => {
    await logoutUser().catch(() => {});
    setUser(null);
  }, []);

  const value = {
    user,
    isAuthenticated: Boolean(user && serverOnline === true),
    isAdmin:
      String(user?.role_code || user?.role || "").toUpperCase() === "ADMIN",
    loading,
    serverOnline,
    checkHealth,
    login,
    logout,
  };

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth() {
  const context = useContext(AuthContext);
  if (!context) {
    throw new Error("useAuth must be used within an AuthProvider");
  }
  return context;
}
