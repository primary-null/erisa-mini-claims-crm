import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { useLocation } from "react-router-dom";
import { useAuth } from "./AuthContext";
import { api } from "../lib/api";
import {
  AREA_FIRST_TIP,
  areaForPath,
  markSeen,
  noteTourOffered,
  shouldOfferTour,
  type GuideArea,
  type GuideState,
  type HelpTopicId,
} from "../lib/guide";
import { setSplitDeskEnabled, splitDeskEnabled } from "../lib/deskPrefs";

interface GuideContextValue {
  guide: GuideState | undefined;
  area: GuideArea | null;
  welcomeOpen: boolean;
  tourRunning: boolean;
  /** Which "?" popover is open (one at a time), by HelpTip instance id. */
  openTip: string | null;
  setOpenTip: (instanceId: string | null) => void;
  /** A HelpTip showing this topic may open itself as the area's first-visit tip. */
  claimAutoTip: (topic: HelpTopicId, instanceId: string) => boolean;
  autoTipInstance: string | null;
  startTour: () => void;
  finishTour: (completed: boolean, visited: GuideArea[]) => void;
  postponeTour: () => void;
  skipTour: () => void;
  showAreaTip: () => void;
  resetTips: () => void;
}

const GuideContext = createContext<GuideContextValue | null>(null);

export function GuideProvider({ children }: { children: ReactNode }) {
  const { user } = useAuth();
  const location = useLocation();
  const area = areaForPath(location.pathname);
  const [guide, setGuide] = useState<GuideState | undefined>(user?.guide);
  const [welcomeOpen, setWelcomeOpen] = useState(false);
  const [tourRunning, setTourRunning] = useState(false);
  const [openTip, setOpenTip] = useState<string | null>(null);
  const [autoTopic, setAutoTopicState] = useState<HelpTopicId | null>(null);
  // Two tips with the same topic can render in one commit; the ref lets only the first claim it.
  const autoTopicRef = useRef<HelpTopicId | null>(null);
  const setAutoTopic = useCallback((topic: HelpTopicId | null) => {
    autoTopicRef.current = topic;
    setAutoTopicState(topic);
  }, []);
  const [autoTipInstance, setAutoTipInstance] = useState<string | null>(null);
  const saving = useRef<Promise<unknown>>(Promise.resolve());
  const splitBeforeTour = useRef(false);
  const guideRef = useRef(guide);
  guideRef.current = guide;

  useEffect(() => {
    setGuide(user?.guide);
  }, [user]);

  const save = useCallback((next: GuideState | null) => {
    setGuide(next ?? { tour: "unseen", seen: [] });
    // Saves run in order; a failed save only loses UI progress, never data.
    saving.current = saving.current
      .then(() => api.patchMe({ guide: next }))
      .catch(() => undefined);
  }, []);

  const userId = user?.id;
  useEffect(() => {
    if (userId === undefined || tourRunning) return;
    if (shouldOfferTour(guide, userId)) {
      noteTourOffered(userId);
      setWelcomeOpen(true);
    }
  }, [guide, userId, tourRunning]);

  // The first visit to an area opens that area's main tip once.
  useEffect(() => {
    if (!guide || !area || welcomeOpen || tourRunning) {
      setAutoTopic(null);
      return;
    }
    // Wait for a tour decision before showing tips on a brand-new account.
    if (guide.tour === "unseen") return;
    setAutoTopic(guide.seen.includes(area) ? null : AREA_FIRST_TIP[area]);
  }, [guide, area, welcomeOpen, tourRunning, setAutoTopic]);

  const claimAutoTip = useCallback(
    (topic: HelpTopicId, instanceId: string) => {
      if (topic !== autoTopicRef.current || !area) return false;
      setAutoTopic(null);
      setAutoTipInstance(instanceId);
      setOpenTip(instanceId);
      const current = guideRef.current;
      if (current) save(markSeen(current, [area]));
      return true;
    },
    // autoTopic is listed so tips re-check when a new first-visit tip is queued.
    [autoTopic, area, save, setAutoTopic],
  );

  const startTour = useCallback(() => {
    if (userId !== undefined) noteTourOffered(userId);
    setWelcomeOpen(false);
    setOpenTip(null);
    setAutoTopic(null);
    splitBeforeTour.current = splitDeskEnabled();
    if (splitBeforeTour.current) {
      setSplitDeskEnabled(false);
      window.dispatchEvent(new Event("erisa-desk-prefs"));
    }
    setTourRunning(true);
  }, [userId, setAutoTopic]);

  const finishTour = useCallback(
    (completed: boolean, visited: GuideArea[]) => {
      setTourRunning(false);
      if (splitBeforeTour.current) {
        splitBeforeTour.current = false;
        setSplitDeskEnabled(true);
        window.dispatchEvent(new Event("erisa-desk-prefs"));
      }
      const current = guideRef.current ?? { tour: "unseen", seen: [] };
      // Leaving a replay early keeps an earlier full run on record.
      const tour = completed || current.tour === "done" ? "done" : "skipped";
      save(markSeen({ ...current, tour }, visited));
    },
    [save],
  );

  const postponeTour = useCallback(() => {
    setWelcomeOpen(false);
    const current = guideRef.current ?? { tour: "unseen", seen: [] };
    save({ ...current, tour: "later" });
  }, [save]);

  const skipTour = useCallback(() => {
    setWelcomeOpen(false);
    const current = guideRef.current ?? { tour: "unseen", seen: [] };
    save({ ...current, tour: "skipped" });
  }, [save]);

  const showAreaTip = useCallback(() => {
    if (!area) return;
    setOpenTip(null);
    setAutoTopic(AREA_FIRST_TIP[area]);
  }, [area, setAutoTopic]);

  const resetTips = useCallback(() => {
    const current = guideRef.current ?? { tour: "unseen", seen: [] };
    // Keep the tour decision; only the first-visit tips come back.
    save({ tour: current.tour === "unseen" ? "later" : current.tour, seen: [] });
  }, [save]);

  const value = useMemo<GuideContextValue>(
    () => ({
      guide,
      area,
      welcomeOpen,
      tourRunning,
      openTip,
      setOpenTip,
      claimAutoTip,
      autoTipInstance,
      startTour,
      finishTour,
      postponeTour,
      skipTour,
      showAreaTip,
      resetTips,
    }),
    [
      guide,
      area,
      welcomeOpen,
      tourRunning,
      openTip,
      claimAutoTip,
      autoTipInstance,
      startTour,
      finishTour,
      postponeTour,
      skipTour,
      showAreaTip,
      resetTips,
    ],
  );

  return <GuideContext.Provider value={value}>{children}</GuideContext.Provider>;
}

/** Guide state, or null outside the signed-in desk (tests, login page). */
export function useGuide(): GuideContextValue | null {
  return useContext(GuideContext);
}
