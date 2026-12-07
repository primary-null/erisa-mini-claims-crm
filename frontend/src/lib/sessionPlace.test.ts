import { afterEach, describe, expect, it } from "vitest";
import {
  SESSION_PLACE_KEY,
  destinationAfterAuth,
  isAllowedDeskPath,
  forgetSessionPlaceIfPath,
  parseSessionPlace,
  placeHref,
  readSessionPlace,
  saveSessionPlace,
} from "./sessionPlace";

afterEach(() => {
  localStorage.clear();
});

describe("sessionPlace", () => {
  it("allows desk routes and claim ids, not open redirects", () => {
    expect(isAllowedDeskPath("/work-queue")).toBe(true);
    expect(isAllowedDeskPath("/claims/5918666")).toBe(true);
    expect(isAllowedDeskPath("/claims/5918666?view=today")).toBe(true);
    expect(isAllowedDeskPath("//evil")).toBe(false);
    expect(isAllowedDeskPath("/login")).toBe(false);
    expect(isAllowedDeskPath("https://example.com")).toBe(false);
  });

  it("round-trips a place for one user only", () => {
    saveSessionPlace("k.nguyen@erisarecovery.com", "/claims/5918666", "?pinned=1");
    expect(readSessionPlace("k.nguyen@erisarecovery.com")).toEqual({
      userKey: "k.nguyen@erisarecovery.com",
      path: "/claims/5918666",
      search: "?pinned=1",
    });
    expect(readSessionPlace("m.chen@erisarecovery.com")).toBeNull();
    expect(placeHref(readSessionPlace("k.nguyen@erisarecovery.com")!)).toBe(
      "/claims/5918666?pinned=1",
    );
  });

  it("returns analysts to the interrupted route, admins to the portal", () => {
    saveSessionPlace("k.nguyen@erisarecovery.com", "/claims/1", "");
    expect(
      destinationAfterAuth({
        user: { email: "k.nguyen@erisarecovery.com", role: "analyst" },
        from: "/login",
      }),
    ).toBe("/claims/1");
    expect(
      destinationAfterAuth({
        user: { email: "k.nguyen@erisarecovery.com", role: "analyst" },
        from: "/dashboard",
      }),
    ).toBe("/dashboard");
    expect(
      destinationAfterAuth({
        user: { email: "admin@erisarecovery.com", role: "admin" },
        from: "/work-queue",
      }),
    ).toBe("/admin");
    expect(parseSessionPlace({ userKey: "x", path: "/login" })).toBeNull();
    forgetSessionPlaceIfPath("/claims/1");
    expect(readSessionPlace("k.nguyen@erisarecovery.com")?.path).toBe("/work-queue");
    expect(localStorage.getItem(SESSION_PLACE_KEY)).toContain("k.nguyen");
  });
});
