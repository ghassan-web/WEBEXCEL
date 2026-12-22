import { useState, useEffect } from "react";
import { useNavigate, useLocation, useSearchParams } from "react-router-dom";
import { useAuth } from "../context/AuthContext";
import {
  LockClosedIcon,
  UserIcon,
  ArrowRightIcon,
  ExclamationCircleIcon,
  EyeIcon,
  EyeSlashIcon,
  InformationCircleIcon,
  CheckIcon,
  ShieldCheckIcon,
  DocumentArrowUpIcon,
  AdjustmentsHorizontalIcon,
  ArrowsRightLeftIcon,
} from "@heroicons/react/24/outline";
import indoreLogo from "../assets/indore.png";
import indoreLogoWhite from "../assets/indore-white.png";
import indoreBuilding from "../assets/Building.jpg";
import { Button } from "../components/ui";
import IndoreLoader from "../components/common/IndoreLoader";
import ModuleRedirect from "../components/common/ModuleRedirect";
import { hasExternalPortal, redirectToModule } from "../utils/moduleNavigation";

// Official Brand Icons for SSO Providers (UI parity with example-frontend)
function GoogleIcon({ className = "w-4 h-4 sm:w-4.5 sm:h-4.5" }) {
  return (
    <svg className={className} viewBox="0 0 24 24" aria-hidden="true">
      <path
        fill="#4285F4"
        d="M22.56 12.25c0-.78-.07-1.53-.2-2.25H12v4.26h5.92c-.26 1.37-1.04 2.53-2.21 3.31v2.77h3.57c2.08-1.92 3.28-4.74 3.28-8.09z"
      />
      <path
        fill="#34A853"
        d="M12 23c2.97 0 5.46-.98 7.28-2.66l-3.57-2.77c-.98.66-2.23 1.06-3.71 1.06-2.86 0-5.29-1.93-6.16-4.53H2.18v2.84C3.99 20.53 7.7 23 12 23z"
      />
      <path
        fill="#FBBC05"
        d="M5.84 14.09c-.22-.66-.35-1.36-.35-2.09s.13-1.43.35-2.09V7.06H2.18C1.43 8.55 1 10.22 1 12s.43 3.45 1.18 4.94l2.85-2.22.81-.63z"
      />
      <path
        fill="#EA4335"
        d="M12 5.38c1.62 0 3.06.56 4.21 1.64l3.15-3.15C17.45 2.09 14.97 1 12 1 7.7 1 3.99 3.47 2.18 7.06l3.66 2.84c.87-2.6 3.3-4.52 6.16-4.52z"
      />
    </svg>
  );
}

function MicrosoftIcon({ className = "w-4 h-4 sm:w-4.5 sm:h-4.5" }) {
  return (
    <svg className={className} viewBox="0 0 21 21" aria-hidden="true">
      <rect x="1" y="1" width="9" height="9" fill="#f25022" />
      <rect x="11" y="1" width="9" height="9" fill="#7fba00" />
      <rect x="1" y="11" width="9" height="9" fill="#00a4ef" />
      <rect x="11" y="11" width="9" height="9" fill="#ffb900" />
    </svg>
  );
}

const HIGHLIGHTS = [
  "Cedant OS Claim & InfoPack in one workspace",
  "Standardized column mapping across cedants",
  "Direct reconciliation with internal OSCLN",
];

const PIPELINE = [
  {
    icon: DocumentArrowUpIcon,
    label: "Upload",
    desc: "Cedant claim files",
  },
  {
    icon: AdjustmentsHorizontalIcon,
    label: "Map",
    desc: "Standardize columns",
  },
  {
    icon: ArrowsRightLeftIcon,
    label: "Match",
    desc: "Internal OSCLN data",
  },
];

export default function LoginPage() {
  const navigate = useNavigate();
  const location = useLocation();
  const [searchParams] = useSearchParams();
  const { login, isAuthenticated, loading: authLoading } = useAuth();

  const [usernameOrEmail, setUsernameOrEmail] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [loading, setLoading] = useState(false);
  const [errorMsg, setErrorMsg] = useState("");
  const [ssoNotice, setSsoNotice] = useState("");
  const [initialHasToken] = useState(() => {
    try {
      const params = new URLSearchParams(window.location.search);
      return Boolean(params.get("token"));
    } catch {
      return false;
    }
  });
  const [isTokenAuthenticating, setIsTokenAuthenticating] =
    useState(initialHasToken);

  // Handle Portal Utama RS256 token handoff (?token=...)
  useEffect(() => {
    const token = searchParams.get("token");
    if (!token) return;

    setIsTokenAuthenticating(true);
    // Segera hapus token dari address bar & browser history
    window.history.replaceState(
      window.history.state,
      "",
      `${window.location.pathname}${window.location.hash}`
    );

    let cancelled = false;
    const authenticate = async () => {
      setLoading(true);
      setErrorMsg("");
      try {
        if (
          token.includes("${") ||
          token.includes("encodeURIComponent(") ||
          ["undefined", "null"].includes(token)
        ) {
          throw new Error(
            "Link login masih berisi contoh kode, bukan token asli. Buat URL dari nilai accessToken di aplikasi pengirim."
          );
        }
        await login("", "", token);
        if (cancelled) return;
        const destination = location.state?.from?.pathname || "/overview";
        navigate(destination, { replace: true });
      } catch (err) {
        if (!cancelled) {
          setErrorMsg(
            err.message || "The sign-in link is invalid or has expired."
          );
        }
      } finally {
        if (!cancelled) {
          setLoading(false);
        }
      }
    };

    authenticate();
    return () => {
      cancelled = true;
    };
  }, [searchParams, login, navigate, location.state?.from?.pathname]);

  useEffect(() => {
    if (!authLoading && isAuthenticated && !searchParams.has("token")) {
      const destination = location.state?.from?.pathname || "/overview";
      navigate(destination, { replace: true });
    }
  }, [
    isAuthenticated,
    authLoading,
    navigate,
    location.state?.from?.pathname,
    searchParams,
  ]);

  // UI-only handler untuk tombol SSO (mekanisme OAuth belum diaktifkan)
  const handleSsoClick = (providerName) => {
    setErrorMsg("");
    setSsoNotice(
      `${providerName} SSO belum diaktifkan pada modul OS Claims. Silakan masuk menggunakan username/email & password atau melalui Portal Utama.`
    );
  };

  const handleSubmit = async (e) => {
    e.preventDefault();

    if (!usernameOrEmail.trim() || !password.trim()) {
      setErrorMsg("Please enter both username/email and password.");
      return;
    }

    setLoading(true);
    setErrorMsg("");
    setSsoNotice("");

    try {
      await login(usernameOrEmail.trim(), password, "");
      const destination = location.state?.from?.pathname || "/overview";
      navigate(destination, { replace: true });
    } catch (err) {
      const msg = err?.message || "";
      const isNetworkError =
        msg.includes("Failed to fetch") ||
        msg.includes("NetworkError") ||
        msg.includes("Server backend sedang tidak tersedia");

      if (isNetworkError) {
        setErrorMsg(
          "Unable to connect to the backend server. Please verify your network connection or try again later."
        );
      } else {
        setErrorMsg(msg || "Invalid username/email or password.");
      }
    } finally {
      setLoading(false);
    }
  };

  // Pastikan form login tidak pernah ter-render/flash saat auth masih memuat,
  // sudah terautentikasi, atau saat modul terhubung ke Portal Utama (VITE_MODULE_URL).
  const hasIncomingToken = Boolean(searchParams.get("token")) || isTokenAuthenticating;

  if (authLoading || (isAuthenticated && !hasIncomingToken)) {
    return <IndoreLoader fullScreen message="Memuat workspace..." />;
  }

  if (hasExternalPortal && !hasIncomingToken) {
    return <ModuleRedirect />;
  }

  // Fast Redirect / Portal Token Connecting View (matching example-frontend)
  if (hasIncomingToken) {
    if (!errorMsg) {
      return <IndoreLoader fullScreen message="Memuat workspace..." />;
    }

    return (
      <div className="min-h-screen min-h-[100dvh] w-full flex flex-col items-center justify-center bg-[var(--color-canvas)] px-4 font-sans text-[var(--color-ink)] select-none">
        <div className="w-full max-w-sm bg-[var(--color-surface)] border border-[var(--color-line)] rounded-xl p-6 text-center space-y-4">
          <div className="w-10 h-10 rounded-full bg-[var(--color-danger-soft)] flex items-center justify-center mx-auto text-[var(--color-danger)]">
            <ExclamationCircleIcon className="w-5 h-5" />
          </div>

          <div className="space-y-1">
            <h3 className="text-sm font-semibold text-[var(--color-ink)]">
              Sesi Gagal Terhubung
            </h3>
            <p className="text-xs text-[var(--color-danger)] leading-relaxed">
              {errorMsg}
            </p>
          </div>

          <div className="pt-1 flex flex-col sm:flex-row gap-2">
            {!hasExternalPortal && (
              <button
                type="button"
                onClick={() => {
                  setIsTokenAuthenticating(false);
                  setErrorMsg("");
                }}
                className="flex-1 px-4 py-2 text-xs font-semibold text-white bg-[var(--color-brand)] hover:bg-[var(--color-brand-hover)] rounded-lg transition-colors cursor-pointer"
              >
                Masuk Manual
              </button>
            )}
            <button
              type="button"
              onClick={() => redirectToModule()}
              className={`${
                hasExternalPortal
                  ? "w-full text-white bg-[var(--color-brand)] hover:bg-[var(--color-brand-hover)]"
                  : "text-[var(--color-ink)] bg-[var(--color-surface-sunken)] hover:bg-[var(--color-line)]"
              } px-4 py-2 text-xs font-semibold rounded-lg transition-colors cursor-pointer`}
            >
              Kembali ke Portal
            </button>
          </div>
        </div>
      </div>
    );
  }

  return (
    <div className="h-screen h-[100dvh] w-full flex bg-gradient-to-b from-[#FAFBFD] via-[#F3F6FA] to-[#E9EFF6] font-sans text-[var(--color-ink)] select-none overflow-hidden">
      {/* LEFT — BRAND PANEL (48% di lg, 50% di xl, sama persis dengan example-frontend) */}
      <div className="hidden lg:block relative lg:w-[48%] xl:w-[50%] h-full overflow-hidden shrink-0 bg-[#18223f]">
        {/* Foto gedung dari assets/Building.jpg */}
        <img
          src={indoreBuilding}
          alt="Indonesia Re Building"
          className="absolute inset-0 w-full h-full object-cover"
        />

        <div className="absolute inset-0 bg-[#18223f]/55" />
        <div className="absolute inset-0 bg-gradient-to-t from-[#18223f] via-[#18223f]/75 to-[#18223f]/15" />

        <div className="relative z-10 h-full flex flex-col justify-between p-6 lg:p-8 xl:p-10">
          {/* Top: logo + label produk */}
          <div className="flex items-center justify-between gap-4">
            <img
              src={indoreLogoWhite}
              alt="Indonesia Re"
              className="h-9 sm:h-11 w-auto object-contain"
            />

            <span className="text-xs text-white/65 tracking-wide">
              OS Claims Hub
            </span>
          </div>

          {/* Bottom: pesan utama, checklist, alur kerja */}
          <div>
            {/* Aksen 3 warna logo Indonesia Re */}
            <div className="flex gap-1 mb-3" aria-hidden="true">
              <span className="w-5 h-[3px] bg-[#ED1B34]" />
              <span className="w-5 h-[3px] bg-[#194E82]" />
              <span className="w-5 h-[3px] bg-[#46A748]" />
            </div>

            <h2 className="text-2xl xl:text-3xl font-semibold text-white leading-tight tracking-tight max-w-md">
              OS Claims Reconciliation
            </h2>

            <p className="text-xs xl:text-sm text-white/70 leading-relaxed mt-2 max-w-md">
              Upload, standardize, and reconcile cedant claim reports in one workspace.
            </p>

            {/* Checklist */}
            <ul className="mt-4 space-y-2 max-w-md">
              {HIGHLIGHTS.map((item) => (
                <li
                  key={item}
                  className="flex items-start gap-2.5 text-xs xl:text-sm text-white/90 leading-snug"
                >
                  <span className="mt-[1px] w-3.5 h-3.5 rounded-full bg-white/15 border border-white/25 flex items-center justify-center shrink-0">
                    <CheckIcon className="w-2.5 h-2.5 text-white stroke-[3]" />
                  </span>
                  <span>{item}</span>
                </li>
              ))}
            </ul>

            {/* Pipeline Strip */}
            <div className="mt-4 max-w-md flex items-stretch border border-white/15 bg-[#18223f]/40 rounded-[var(--radius-control)] divide-x divide-white/15">
              {PIPELINE.map(({ icon: Icon, label, desc }) => (
                <div key={label} className="flex-1 min-w-0 px-2.5 py-2">
                  <Icon
                    className="w-3.5 h-3.5 text-white/80 mb-1"
                    aria-hidden="true"
                  />
                  <p className="text-xs font-semibold text-white">{label}</p>
                  <p className="text-[10px] xl:text-[11px] text-white/60 leading-tight mt-0.5">
                    {desc}
                  </p>
                </div>
              ))}
            </div>

            {/* Catatan akses */}
            <div className="mt-4 pt-3 border-t border-white/15 flex items-center gap-2 text-[10px] xl:text-[11px] text-white/60">
              <ShieldCheckIcon
                className="w-3.5 h-3.5 shrink-0"
                aria-hidden="true"
              />
              <span>
                Access is limited to authorized users of PT Reasuransi Indonesia Utama.
              </span>
            </div>
          </div>
        </div>
      </div>

      {/* RIGHT — LOGIN FORM (identik dengan example-frontend termasuk tombol SSO UI) */}
      <div className="w-full flex-1 min-w-0 h-full flex flex-col justify-between items-center bg-gradient-to-b from-[#FAFBFD] via-[#F3F6FA] to-[#E9EFF6] px-4 py-3 sm:py-6 relative overflow-hidden">
        {/* Subtle Ambient Decorative Accents */}
        <div className="absolute -top-32 -left-32 w-96 h-96 rounded-full bg-blue-200/25 blur-3xl pointer-events-none" />
        <div className="absolute -bottom-32 -right-32 w-96 h-96 rounded-full bg-sky-200/25 blur-3xl pointer-events-none" />

        {/* Main Centered Login Container */}
        <div className="w-full max-w-[340px] sm:max-w-[360px] my-auto flex flex-col items-center relative z-10">
          {/* Logo & Header */}
          <div className="flex flex-col items-center text-center mb-3 sm:mb-4 w-full">
            <img
              src={indoreLogo}
              alt="Indonesia Re"
              className="h-10 sm:h-12 w-auto object-contain mb-2"
            />

            <h1 className="text-lg sm:text-xl font-extrabold text-[var(--color-ink)] tracking-tight">
              Indonesia Re
            </h1>

            <p className="text-xs text-[var(--color-muted)] mt-0.5">
              OS Claims Platform
            </p>
          </div>

          {/* SSO Options (UI Parity — belum dihubungkan ke OAuth backend) */}
          <div className="w-full space-y-2">
            <button
              type="button"
              disabled={loading}
              onClick={() => handleSsoClick("Google")}
              className="w-full flex items-center justify-center gap-2.5 px-3.5 py-2 sm:py-2.5 bg-white border border-[var(--color-line)] hover:border-[var(--color-brand)]/40 hover:bg-slate-50/90 rounded-[var(--radius-control)] text-xs sm:text-sm font-semibold text-[var(--color-ink)] transition-all shadow-xs cursor-pointer active:scale-[0.99] disabled:opacity-60 disabled:cursor-not-allowed"
            >
              <GoogleIcon className="w-4 h-4 sm:w-4.5 sm:h-4.5 shrink-0" />
              <span>Continue with Google</span>
            </button>

            <button
              type="button"
              disabled={loading}
              onClick={() => handleSsoClick("Microsoft")}
              className="w-full flex items-center justify-center gap-2.5 px-3.5 py-2 sm:py-2.5 bg-white border border-[var(--color-line)] hover:border-[var(--color-brand)]/40 hover:bg-slate-50/90 rounded-[var(--radius-control)] text-xs sm:text-sm font-semibold text-[var(--color-ink)] transition-all shadow-xs cursor-pointer active:scale-[0.99] disabled:opacity-60 disabled:cursor-not-allowed"
            >
              <MicrosoftIcon className="w-4 h-4 sm:w-4.5 sm:h-4.5 shrink-0" />
              <span>Continue with Microsoft</span>
            </button>
          </div>

          {/* SSO Interactive Notice */}
          {ssoNotice && (
            <div className="w-full mt-2.5 p-2 bg-blue-50/90 border border-blue-200/70 rounded-[var(--radius-control)] flex items-start gap-2 text-blue-900 text-xs">
              <InformationCircleIcon className="w-4 h-4 shrink-0 text-blue-600 mt-0.5" />
              <div className="flex-1 leading-snug">
                <p className="font-semibold text-[11px] sm:text-xs">
                  {ssoNotice}
                </p>
              </div>
            </div>
          )}

          {/* Divider */}
          <div className="relative my-3 sm:my-4 w-full flex items-center justify-center">
            <div className="border-t border-[var(--color-line)] w-full" />
            <span className="absolute bg-[#F3F6FA] px-3 text-[10px] sm:text-[11px] font-semibold text-[var(--color-muted)] uppercase tracking-wider">
              or sign in with credentials
            </span>
          </div>

          {/* Error Alert */}
          {errorMsg && (
            <div
              role="alert"
              className="w-full mb-2.5 p-2 bg-[var(--color-danger-soft)] border border-[var(--color-danger)]/30 rounded-[var(--radius-control)] flex items-start gap-2 text-[var(--color-danger)] text-xs font-medium"
            >
              <ExclamationCircleIcon className="w-4 h-4 shrink-0 text-[var(--color-danger)] mt-0.5" />
              <span className="flex-1 leading-snug text-[11px] sm:text-xs">
                {typeof errorMsg === "string" ? errorMsg : String(errorMsg)}
              </span>
            </div>
          )}

          {/* Credential Form */}
          <form
            onSubmit={handleSubmit}
            className="w-full space-y-2.5 sm:space-y-3"
          >
            {/* Username / Email */}
            <div className="space-y-1">
              <label
                htmlFor="login-username"
                className="block text-[11px] sm:text-xs font-semibold text-[var(--color-ink)]"
              >
                Username or Email
              </label>

              <div className="relative">
                <UserIcon className="w-4 h-4 text-[var(--color-muted)] absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none" />

                <input
                  type="text"
                  id="login-username"
                  value={usernameOrEmail}
                  onChange={(e) => setUsernameOrEmail(e.target.value)}
                  placeholder="Enter your username or email"
                  autoComplete="username"
                  className="w-full pl-9 pr-3 py-2 bg-white border border-[var(--color-line)] rounded-[var(--radius-control)] text-xs sm:text-sm text-[var(--color-ink)] placeholder-[var(--color-faint)] focus:outline-none focus:ring-2 focus:ring-[var(--color-brand)]/20 focus:border-[var(--color-brand)] transition-colors shadow-xs"
                />
              </div>
            </div>

            {/* Password */}
            <div className="space-y-1">
              <label
                htmlFor="login-password"
                className="block text-[11px] sm:text-xs font-semibold text-[var(--color-ink)]"
              >
                Password
              </label>

              <div className="relative">
                <LockClosedIcon className="w-4 h-4 text-[var(--color-muted)] absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none" />

                <input
                  type={showPassword ? "text" : "password"}
                  id="login-password"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  placeholder="Enter your password"
                  autoComplete="current-password"
                  className="w-full pl-9 pr-9 py-2 bg-white border border-[var(--color-line)] rounded-[var(--radius-control)] text-xs sm:text-sm text-[var(--color-ink)] placeholder-[var(--color-faint)] focus:outline-none focus:ring-2 focus:ring-[var(--color-brand)]/20 focus:border-[var(--color-brand)] transition-colors shadow-xs"
                />

                <button
                  type="button"
                  aria-label={showPassword ? "Hide password" : "Show password"}
                  onClick={() => setShowPassword(!showPassword)}
                  className="absolute right-2.5 top-1/2 -translate-y-1/2 text-[var(--color-muted)] hover:text-[var(--color-ink)] cursor-pointer p-1"
                >
                  {showPassword ? (
                    <EyeSlashIcon className="w-3.5 h-3.5" />
                  ) : (
                    <EyeIcon className="w-3.5 h-3.5" />
                  )}
                </button>
              </div>
            </div>

            {/* Submit Button */}
            <div className="pt-1">
              <Button
                type="submit"
                id="login-submit"
                variant="primary"
                fullWidth
                loading={loading}
                icon={loading ? undefined : ArrowRightIcon}
                className="h-9 sm:h-10 text-xs sm:text-sm font-bold shadow-sm"
              >
                {loading ? "Signing in..." : "Sign In"}
              </Button>
            </div>

            {/* Support Note */}
            <div className="pt-1.5 text-center">
              <p className="text-[11px] text-[var(--color-muted)]">
                Contact the system administrator if you require account access assistance.
              </p>
            </div>
          </form>
        </div>

        {/* Page Footer */}
        <footer className="w-full text-center py-2 text-[11px] text-[var(--color-muted)] space-y-0.5 relative z-10 shrink-0">
          <p>
            &copy; {new Date().getFullYear()} PT Reasuransi Indonesia Utama (Persero). All rights reserved.
          </p>
          <p className="font-mono text-[10px] text-[var(--color-faint)]">
            OS Claims Reconciliation Hub
          </p>
        </footer>
      </div>
    </div>
  );
}
