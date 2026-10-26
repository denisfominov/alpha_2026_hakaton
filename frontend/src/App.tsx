import { useEffect, useState } from "react";
import { getMe } from "./api";
import { Shell, type Page } from "./components/Shell";
import { HomePage } from "./pages/HomePage";
import { InsightPage } from "./pages/InsightPage";
import { InsightsPage } from "./pages/InsightsPage";
import { LoginPage } from "./pages/LoginPage";
import { saveSelection } from "./selection";
import { loadSession, saveSession, SESSION_EXPIRED, type Session } from "./session";

type Route = { page: Page; insightId?: string };

const INSIGHT = /^#\/insight\/([\w-]+)$/;

function routeFromHash(): Route {
  const hash = window.location.hash;
  const insight = hash.match(INSIGHT);
  if (insight) return { page: "insights", insightId: insight[1] };
  return { page: hash === "#/insights" ? "insights" : "home" };
}

export default function App() {
  const [route, setRoute] = useState<Route>(routeFromHash);
  const [session, setSession] = useState<Session | null>(loadSession);

  useEffect(() => {
    const onExpired = () => setSession(null);
    window.addEventListener(SESSION_EXPIRED, onExpired);
    return () => window.removeEventListener(SESSION_EXPIRED, onExpired);
  }, []);

  useEffect(() => {
    const token = session?.token;
    if (!token) return;
    getMe()
      .then((user) => {
        const next = { token, user };
        saveSession(next);
        setSession(next);
      })
      .catch(() => undefined);
  }, [session?.token]);

  useEffect(() => {
    const onHash = () => {
      setRoute(routeFromHash());
      window.scrollTo(0, 0);
    };
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);

  const navigate = (next: Page) => {
    window.location.hash = next === "home" ? "#/" : `#/${next}`;
  };

  const signIn = (next: Session) => {
    saveSelection(null);
    saveSession(next);
    setSession(next);
  };

  const signOut = () => {
    saveSession(null);
    saveSelection(null);
    setSession(null);
    window.location.hash = "#/";
  };

  if (!session) return <LoginPage onLogin={signIn} />;

  return (
    <Shell page={route.page} onNavigate={navigate} user={session.user} onLogout={signOut}>
      {route.page === "home" && <HomePage onOpenInsights={() => navigate("insights")} />}
      {route.page === "insights" && !route.insightId && <InsightsPage user={session.user} />}
      {route.insightId && <InsightPage insightId={route.insightId} onBack={() => navigate("insights")} />}
    </Shell>
  );
}
