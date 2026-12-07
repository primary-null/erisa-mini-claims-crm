import { CloudFog, Moon, Sun } from "lucide-react";
import { useTheme, type Theme } from "../context/ThemeContext";

const NEXT: Record<Theme, Theme> = {
  light: "gray",
  gray: "dark",
  dark: "light",
};

const LABEL: Record<Theme, string> = {
  light: "Light",
  gray: "Gray",
  dark: "Dark",
};

export function ThemeToggle() {
  const { theme, toggle } = useTheme();
  const next = NEXT[theme];

  return (
    <button
      type="button"
      onClick={toggle}
      aria-label={`Switch to ${LABEL[next]} mode`}
      title={`Appearance: ${LABEL[theme]}. Next: ${LABEL[next]}`}
      className="inline-flex h-8 w-8 items-center justify-center rounded-md border border-line bg-surface text-muted transition-colors hover:bg-lift hover:text-ink"
    >
      {theme === "dark" ? (
        <Sun aria-hidden="true" strokeWidth={1.75} className="h-4 w-4" />
      ) : theme === "gray" ? (
        <Moon aria-hidden="true" strokeWidth={1.75} className="h-4 w-4" />
      ) : (
        <CloudFog aria-hidden="true" strokeWidth={1.75} className="h-4 w-4" />
      )}
    </button>
  );
}
