import "@fontsource-variable/onest/wght.css";
import "@fontsource-variable/atkinson-hyperlegible-mono/wght.css";
import "./styles.css";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { createRoot } from "react-dom/client";
import { Link, NavLink, Outlet, ScrollRestoration, createBrowserRouter, useLocation, useNavigation } from "react-router";
import { RouterProvider } from "react-router/dom";
import { hasToken, setToken, takeTokenFromUrl } from "./api";
import { Dialog, Notice, useSlider } from "./ui";

takeTokenFromUrl();

function Shell() {
  const location = useLocation();
  const busy = useNavigation().state === "loading";
  const nav = useRef<HTMLElement>(null);
  const [away, setAway] = useState(false);
  const [asking, setAsking] = useState(false);
  useSlider(nav, location.pathname);
  useEffect(() => {
    let last = scrollY;
    const onScroll = () => {
      if (Math.abs(scrollY - last) < 6) return;
      setAway(scrollY > last && scrollY > 120);
      last = scrollY;
    };
    addEventListener("scroll", onScroll, { passive: true });
    return () => removeEventListener("scroll", onScroll);
  }, []);
  function keep(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setToken(String(new FormData(e.currentTarget).get("token")).trim());
    window.location.reload();
  }
  return (
    <>
      <a className="skip" href="#main">Skip to the content</a>
      <header className={`top${away ? " is-away" : ""}${location.pathname === "/" ? " is-over" : ""}`}>
        <Link to="/" className="wordmark" viewTransition>PatchProof</Link>
        <nav ref={nav} aria-label="Main">
          <NavLink to="/incidents" viewTransition>Incidents</NavLink><NavLink to="/benchmark" viewTransition>Benchmark</NavLink>
        </nav>
        {hasToken() ? <span className="access">Approver</span>
          : <button type="button" className="access quiet" onClick={() => setAsking(true)}>Read-only</button>}
        {busy && <i className="progress" role="progressbar" aria-label="Loading the page" />}
      </header>
      <Outlet />
      <ScrollRestoration />
      {asking && (
        <Dialog title="This tab is read-only" onClose={() => setAsking(false)}>
          <form onSubmit={keep}>
            <p>Starting runs and deciding on patches needs the approver token. <code>patchproof serve</code> prints a link that carries it. You can also paste the token here; it is kept for this tab only.</p>
            <label>Token<input name="token" type="password" required autoComplete="off" /></label>
            <button className="button is-main">Use this token</button>
          </form>
        </Dialog>
      )}
    </>
  );
}

const Lost = () => (
  <main id="main" className="page"><Notice title="There is nothing here"><p>The address does not match any page.</p><Link className="button" to="/incidents" viewTransition>Open the incidents</Link></Notice></main>
);
const Broke = () => (
  <main id="main" className="page"><Notice title="This screen broke"><p>Reload the page. The run itself is not affected.</p><button type="button" className="button" onClick={() => location.reload()}>Reload</button></Notice></main>
);

const router = createBrowserRouter([{
  element: <Shell />,
  hydrateFallbackElement: <main className="page" aria-busy="true" />,
  children: [{
    errorElement: <Broke />,
    children: [
      { path: "/", lazy: () => import("./pages/Landing") },
      { path: "/incidents", lazy: () => import("./pages/Incidents") },
      { path: "/incidents/:id", lazy: () => import("./pages/Incident") },
      { path: "/benchmark", lazy: () => import("./pages/Benchmark") },
      { path: "*", element: <Lost /> },
    ],
  }],
}]);

createRoot(document.getElementById("root")!).render(<RouterProvider router={router} />);
