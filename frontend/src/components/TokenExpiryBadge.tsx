import { useEffect, useState } from "react";

import { useAuth } from "../auth/AuthContext";

/**
 * Dev/demo affordance (Part 6, item 4): shows a live countdown to access-token
 * expiry and a button to force it early, so the refresh flow can be demonstrated
 * in seconds instead of waiting out the real 2-minute window.
 */
export function TokenExpiryBadge() {
  const { accessTokenExpiresAt, forceExpireAccessToken, isAuthenticated } = useAuth();
  const [now, setNow] = useState(Date.now());

  useEffect(() => {
    const id = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(id);
  }, []);

  if (!isAuthenticated || accessTokenExpiresAt === null) return null;

  const secondsLeft = Math.max(0, Math.round((accessTokenExpiresAt - now) / 1000));

  return (
    <div className="token-badge" title="Dev affordance for demoing the silent refresh flow">
      <span className={secondsLeft <= 15 ? "token-badge-time token-badge-time-low" : "token-badge-time"}>
        token: {secondsLeft}s
      </span>
      <button type="button" className="link-button" onClick={forceExpireAccessToken}>
        Force expire
      </button>
    </div>
  );
}
