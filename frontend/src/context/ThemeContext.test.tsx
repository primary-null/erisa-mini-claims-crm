import { beforeEach, describe, expect, it } from "vitest";
import { applyThemeClass, readStoredTheme } from "./ThemeContext";

describe("ThemeContext helpers", () => {
  beforeEach(() => {
    localStorage.clear();
    document.documentElement.classList.remove("dark", "gray");
    delete document.documentElement.dataset.theme;
  });

  it("reads stored dark theme from localStorage", () => {
    localStorage.setItem("erisa-theme", "dark");
    expect(readStoredTheme()).toBe("dark");
  });

  it("applies dark class and dataset theme when set to dark", () => {
    applyThemeClass("dark");
    expect(document.documentElement.classList.contains("dark")).toBe(true);
    expect(document.documentElement.dataset.theme).toBe("dark");
  });

  it("removes dark class and sets dataset theme to light when set to light", () => {
    applyThemeClass("dark");
    applyThemeClass("light");
    expect(document.documentElement.classList.contains("dark")).toBe(false);
    expect(document.documentElement.dataset.theme).toBe("light");
  });

  it("reads and applies gray as a third theme class", () => {
    localStorage.setItem("erisa-theme", "gray");
    expect(readStoredTheme()).toBe("gray");
    applyThemeClass("gray");
    expect(document.documentElement.classList.contains("gray")).toBe(true);
    expect(document.documentElement.classList.contains("dark")).toBe(false);
    expect(document.documentElement.dataset.theme).toBe("gray");
  });
});
