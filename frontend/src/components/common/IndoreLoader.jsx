import indoreLogo from "../../assets/indore.png";

/**
 * Clean Brand Loader with Indonesia Re logo and animated loading bar
 * (matching example-frontend/src/components/common/IndoreLoader.jsx).
 */
export default function IndoreLoader({
  message = "Memuat...",
  fullScreen = false,
  compact = false,
  className = "",
}) {
  return (
    <div
      className={`flex flex-col items-center justify-center font-sans select-none ${
        fullScreen
          ? "min-h-screen min-h-[100dvh] bg-[var(--color-canvas)]"
          : "min-h-[42vh] py-10"
      } ${className}`}
    >
      <style>{`
        @keyframes indore-progress-sweep {
          0% { transform: translateX(-100%); width: 45%; }
          50% { transform: translateX(65%); width: 55%; }
          100% { transform: translateX(220%); width: 45%; }
        }
        .indore-progress-sweep {
          position: absolute;
          top: 0;
          bottom: 0;
          left: 0;
          border-radius: 9999px;
          animation: indore-progress-sweep 1.35s ease-in-out infinite;
        }
      `}</style>

      {!compact && (
        <img
          src={indoreLogo}
          alt="Indonesia Re"
          className="mb-4 h-8 w-auto object-contain"
        />
      )}

      <div className="relative h-[3px] w-36 overflow-hidden rounded-full bg-[var(--color-line)]">
        <div className="indore-progress-sweep bg-[var(--color-brand)]" />
      </div>

      {message && (
        <span className="mt-3 text-xs font-medium text-[var(--color-ink-muted)]">
          {message}
        </span>
      )}
    </div>
  );
}
