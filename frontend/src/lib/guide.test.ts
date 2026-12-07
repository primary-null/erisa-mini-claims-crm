import { afterEach, describe, expect, it } from "vitest";
import {
  AREA_FIRST_TIP,
  HELP_TOPICS,
  TOUR_STEPS,
  areaForPath,
  clearTourOffer,
  helpBody,
  markSeen,
  noteTourOffered,
  parseGuide,
  shouldOfferTour,
  tipOfTheDay,
  visibleTips,
} from "./guide";

afterEach(() => {
  sessionStorage.clear();
});

describe("guide state", () => {
  it("reads server progress leniently", () => {
    expect(parseGuide({ tour: "done", seen: ["claim", 4] })).toEqual({ tour: "done", seen: ["claim"] });
    expect(parseGuide({ tour: "sideways" })).toEqual({ tour: "unseen", seen: [] });
    expect(parseGuide(undefined)).toBeUndefined();
  });

  it("adds areas once", () => {
    const start = { tour: "skipped" as const, seen: ["claim"] };
    expect(markSeen(start, ["claim", "import"])).toEqual({ tour: "skipped", seen: ["claim", "import"] });
    expect(markSeen(start, ["claim"])).toBe(start);
  });

  it("offers the tour until a decision, once per sign-in", () => {
    expect(shouldOfferTour({ tour: "unseen", seen: [] }, 7)).toBe(true);
    expect(shouldOfferTour({ tour: "later", seen: [] }, 7)).toBe(true);
    expect(shouldOfferTour({ tour: "skipped", seen: [] }, 7)).toBe(false);
    expect(shouldOfferTour({ tour: "done", seen: [] }, 7)).toBe(false);
    expect(shouldOfferTour(undefined, 7)).toBe(false);

    noteTourOffered(7);
    expect(shouldOfferTour({ tour: "later", seen: [] }, 7)).toBe(false);
    expect(shouldOfferTour({ tour: "later", seen: [] }, 8)).toBe(true);
    clearTourOffer();
    expect(shouldOfferTour({ tour: "later", seen: [] }, 7)).toBe(true);
  });
});

describe("guide content", () => {
  it("maps routes to areas", () => {
    expect(areaForPath("/work-queue")).toBe("work-queue");
    expect(areaForPath("/claims/12")).toBe("claim");
    expect(areaForPath("/admin")).toBeNull();
  });

  it("gives every area a first-visit tip from that area", () => {
    for (const [area, topic] of Object.entries(AREA_FIRST_TIP)) {
      expect(HELP_TOPICS[topic].area).toBe(area);
    }
  });

  it("builds topic text from live page values", () => {
    expect(helpBody("queue.views", { today: 54 })).toContain("54 claims on Work Today right now.");
    expect(helpBody("queue.views", { today: 1 })).toContain("1 claim on Work Today");
    expect(helpBody("queue.views")).not.toContain("right now");
    expect(helpBody("dashboard.kpis", { quarantined: 2 })).toContain("2 payments are waiting on Import.");
    expect(helpBody("dashboard.kpis", { quarantined: 0 })).not.toContain("waiting");
  });

  it("keeps admin-only tips from analysts and rotates a daily tip", () => {
    const analyst = visibleTips(false);
    expect(analyst.some((tip) => tip.adminOnly)).toBe(false);
    expect(visibleTips(true).length).toBeGreaterThan(analyst.length);

    const monday = tipOfTheDay(analyst, new Date(2026, 11, 7));
    const tuesday = tipOfTheDay(analyst, new Date(2026, 11, 8));
    expect(monday).not.toEqual(tuesday);
    expect(tipOfTheDay(analyst, new Date(2026, 11, 7, 23))).toEqual(monday);
    expect(tipOfTheDay([])).toBeNull();
  });

  it("names a unique tour target for every spotlight step", () => {
    const ids = TOUR_STEPS.map((step) => step.id);
    expect(new Set(ids).size).toBe(ids.length);
    expect(TOUR_STEPS[0].target).toBeUndefined();
  });
});
