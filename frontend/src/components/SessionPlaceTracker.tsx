import { useEffect } from "react";
import { useLocation } from "react-router-dom";
import { useAuth } from "../context/AuthContext";
import { saveSessionPlace, userPlaceKey } from "../lib/sessionPlace";

/** Writes the current desk URL so a later sign-in can resume it. */
export function SessionPlaceTracker() {
  const { user } = useAuth();
  const location = useLocation();

  useEffect(() => {
    const key = userPlaceKey(user);
    if (!key) return;
    saveSessionPlace(key, location.pathname, location.search);
  }, [user, location.pathname, location.search]);

  return null;
}
