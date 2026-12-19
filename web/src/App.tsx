import { useCallback, useEffect, useMemo, useState } from "react";

import { Api, saveToken, savedToken, type Me } from "./api";
import { Meter } from "./components/Meter";
import { ROLES } from "./format";
import { Admin, type AdminTab } from "./screens/Admin";
import { Approvals } from "./screens/Approvals";
import { Ask } from "./screens/Ask";
import { Review } from "./screens/Review";
import { SignIn } from "./screens/SignIn";

type Route = { page: "ask" } | { page: "review" } | { page: "approvals" } | { page: "admin"; tab: AdminTab };

function parse(hash: string): Route | null {
  const [, page, sub] = hash.replace(/^#/, "").split("/");
  if (page === "ask" || page === "review" || page === "approvals") return { page };
  if (page === "admin") {
    const tab = sub === "journal" || sub === "quality" ? sub : "spend";
    return { page: "admin", tab };
  }
  return null;
}

/** Which screens a role may open; the API checks the same rights again. */
export function pagesFor(role: Me["role"]): Route["page"][] {
  if (role === "admin") return ["admin"];
  if (role === "chief_accountant") return ["ask", "review", "approvals"];
  return ["ask", "review"];
}

const LABELS: Record<Route["page"], string> = {
  ask: "Ask about policies",
  review: "Check postings",
  approvals: "Approvals",
  admin: "Controls",
};

export function App() {
  const [session, setSession] = useState<{ api: Api; me: Me } | null>(null);
  const [restoring, setRestoring] = useState(true);
  const [hash, setHash] = useState(window.location.hash);
  const [waiting, setWaiting] = useState<number | null>(null);

  useEffect(() => {
    const onHash = () => setHash(window.location.hash);
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);

  useEffect(() => {
    const token = savedToken();
    if (!token) {
      setRestoring(false);
      return;
    }
    const api = new Api(token);
    api
      .me()
      .then((me) => setSession({ api, me }))
      .catch(() => saveToken(null))
      .finally(() => setRestoring(false));
  }, []);

  const refreshMe = useCallback(() => {
    if (!session) return;
    session.api
      .me()
      .then((me) => setSession((s) => (s ? { ...s, me } : s)))
      .catch(() => undefined);
  }, [session]);

  useEffect(() => {
    if (session?.me.role !== "chief_accountant") return;
    session.api.approvals().then((a) => setWaiting(a.length)).catch(() => undefined);
  }, [session]);

  const pages = useMemo(() => (session ? pagesFor(session.me.role) : []), [session]);
  const parsed = parse(hash);
  const route: Route | null =
    parsed && pages.includes(parsed.page)
      ? parsed
      : pages[0] === "admin"
        ? { page: "admin", tab: "spend" }
        : pages[0]
          ? ({ page: pages[0] } as Route)
          : null;

  if (restoring) return null;
  if (!session || !route) {
    return (
      <SignIn
        onSignedIn={(api, me, token) => {
          saveToken(token);
          setSession({ api, me });
        }}
      />
    );
  }

  const { api, me } = session;
  return (
    <div className="shell">
      <aside className="rail">
        <div className="wordmark">
          BankB <small>accounting</small>
        </div>
        <nav className="nav" aria-label="Sections">
          {pages.map((p) => (
            <a key={p} href={p === "admin" ? "#/admin/spend" : `#/${p}`} aria-current={route.page === p ? "page" : undefined}>
              {LABELS[p]}
              {p === "approvals" && waiting ? <span className="count">{waiting} waiting</span> : null}
            </a>
          ))}
        </nav>
        <div className="who">
          <div>
            <strong>{me.user_id}</strong>
            <div>
              {ROLES[me.role]}
              {me.role !== "admin" ? `, employee ${me.employee_id}` : ""}
            </div>
          </div>
          {me.role !== "admin" ? <Meter used={me.tokens_today} limit={me.daily_token_limit} /> : null}
          <button
            type="button"
            className="textlink"
            style={{ alignSelf: "flex-start" }}
            onClick={() => {
              saveToken(null);
              setSession(null);
              window.location.hash = "";
            }}
          >
            Sign out
          </button>
        </div>
      </aside>
      <main className="main">
        {route.page === "ask" ? <Ask api={api} onSpent={refreshMe} /> : null}
        {route.page === "review" ? <Review api={api} onSpent={refreshMe} /> : null}
        {route.page === "approvals" ? <Approvals api={api} onCount={setWaiting} /> : null}
        {route.page === "admin" ? <Admin api={api} tab={route.tab} /> : null}
      </main>
    </div>
  );
}
