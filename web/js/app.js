/**
 * The shell: who is signed in, which screen is showing, and nothing else.
 *
 * Routing is a hash and a switch, but `go()` repaints even when the hash it
 * is given is the one already in the bar. That is deliberate: "Evaluate
 * another" navigates from the results screen back to a route it is already
 * notionally on, and a router that only reacts to `hashchange` does nothing
 * at all in that case - which is exactly the dead button this replaces.
 */
import { api, setUnauthorizedHandler, token } from "./api.js";
import { ICONS, h, icon, mount } from "./dom.js";
import { evaluateView } from "./views/evaluate.js";
import { historyView } from "./views/history.js";
import { homeView, logoMark, wordmark } from "./views/home.js";
import { loginView } from "./views/login.js";
import { resultsView } from "./views/results.js";

const root = document.getElementById("app");

let session = null;
let capabilities = { google_sign_in: false };

const currentRoute = () => window.location.hash.replace(/^#\/?/, "").split("/");

/**
 * Navigate, and repaint exactly once.
 *
 * `go` always renders itself, and tells the hashchange listener to stand
 * down for the event it is about to cause. Relying on hashchange alone fails
 * twice over: it does not fire when the target hash is the one already in
 * the bar ("Evaluate another" from the results screen), and it is not
 * dependable when moving from no fragment at all to "#". The listener stays
 * for the browser's own back and forward buttons, which is its real job.
 */
let selfNavigating = false;

function go(route) {
  const target = `#${route}`;
  if (window.location.hash !== target) {
    selfNavigating = true;
    window.location.hash = target;
  }
  render();
  window.scrollTo({ top: 0 });
}

const startGoogle = () => {
  window.location.href = "/api/auth/google/start";
};

// --------------------------------------------------------------- the screens

function screenFor(name, id) {
  if (!session) {
    if (name === "login") {
      return loginView({
        onSignedIn: signedIn,
        onGoogle: startGoogle,
        googleAvailable: capabilities.google_sign_in,
        signupAvailable: capabilities.signup_open,
        signupDomain: capabilities.signup_domain,
        onHome: () => go(""),
      });
    }
    return homeView({ onSignIn: () => go("login"), onHow: () => toSection("how") });
  }

  if (name === "history") return historyView((runId) => go(`run/${runId}`));

  if (name === "run" && id) {
    const holder = h("div.muted", {}, "Loading…");
    api
      .run(id)
      .then((result) => holder.replaceWith(results(result)))
      .catch((caught) => holder.replaceWith(h("div.note.bad", {}, caught.message)));
    return holder;
  }

  // The result of a run just finished is shown in place, without a route of
  // its own: it has not been given an id in the bar yet, and a reload would
  // have nothing to fetch.
  return evaluateView((result) => mount(main, results(result)));
}

const results = (result) =>
  resultsView(result, { onAnother: () => go("evaluate"), onHistory: () => go("history") });

// ----------------------------------------------------------------- the shell

const main = h("main");

function navLink(route, label, path) {
  const [current] = currentRoute();
  const active = current === route || (route === "evaluate" && current === "");
  return h(
    "button.nav-link",
    {
      onclick: () => go(route),
      "aria-current": active ? "page" : null,
      // On a phone the label is hidden and only the icon is left, so the
      // name has to live somewhere a screen reader and a long press find it.
      title: label,
      "aria-label": label,
    },
    icon(path),
    h("span", {}, label),
  );
}

/**
 * Jump to a section of the home page, arriving there first if we are not on
 * it. Written as buttons rather than anchors because the page is rendered,
 * not served: an `href="#how"` would be read by the router as a route.
 */
function toSection(id) {
  const scroll = () =>
    document.getElementById(id)?.scrollIntoView({ behavior: "smooth", block: "start" });
  if (currentRoute()[0] === "") scroll();
  else {
    go("");
    requestAnimationFrame(scroll);
  }
}

const sectionLink = (id, label) =>
  h("button.nav-item", { onclick: () => toSection(id) }, label);

function topbar() {
  const brand = h(
    "button.brand.as-link",
    { onclick: () => go(session ? "evaluate" : ""), "aria-label": "Evalu home" },
    logoMark(),
    wordmark(),
  );

  if (!session) {
    return h("header.topbar", {}, h("div.bar", {},
      brand,
      h("nav.nav-center", {},
        sectionLink("why", "Why"),
        sectionLink("different", "Different"),
        sectionLink("how", "How")),
      h("div.nav", {}, h("button.btn", { onclick: () => go("login") }, "Sign in")),
    ));
  }

  return h("header.topbar", {}, h("div.bar", {},
    brand,
    h("nav.nav-center", {},
      navLink("evaluate", "Evaluate", ICONS.upload),
      navLink("history", "History", ICONS.history)),
    h("div.nav", {},
      h("span.who", { title: session.user.email }, session.user.full_name || session.user.email),
      h("button.nav-link",
        { onclick: signOut, title: "Sign out", "aria-label": "Sign out" },
        icon(ICONS.logout), h("span", {}, "Sign out"))),
  ));
}

/**
 * The bar only takes on a surface once the page has scrolled under it.
 *
 * The listener is attached once for the life of the page; `applyStuck` is
 * called again after each render because the bar is a new element each time.
 */
const applyStuck = () =>
  document.querySelector(".topbar")?.classList.toggle("stuck", window.scrollY > 8);

window.addEventListener("scroll", applyStuck, { passive: true });

function render() {
  const [name, id] = currentRoute();
  mount(root, h("div.shell", {}, topbar(), main));
  applyStuck();
  mount(
    main,
    session && session.ai_configured === false
      ? h("div.note.warn", { style: "margin-bottom:16px" },
          h("div", {},
            h("strong", {}, "No AI credential is configured. "),
            "Nothing can be marked automatically until one is set."))
      : null,
    screenFor(name, id),
  );
  main.className = session ? "" : "full";
}

function signedIn(newSession) {
  session = newSession;
  go("evaluate");
}

function signOut() {
  token.set(null);
  session = null;
  go("");
}

// ------------------------------------------------------------------- startup

setUnauthorizedHandler(() => {
  session = null;
  render();
});

window.addEventListener("hashchange", () => {
  if (selfNavigating) {
    selfNavigating = false;
    return;
  }
  render();
});

/**
 * Finish a Google sign-in.
 *
 * Supabase sends the browser back to the site root with its token in the
 * fragment. The token is handed to the server, which is the only party that
 * can turn it into an identity, and is then wiped from the address bar so it
 * does not sit in history or get pasted into a bug report.
 */
async function completeGoogle() {
  const fragment = new URLSearchParams(window.location.hash.slice(1));
  const supabaseToken = fragment.get("access_token");
  if (!supabaseToken) return false;

  history.replaceState(null, "", window.location.pathname);
  try {
    const result = await api.google(supabaseToken);
    token.set(result.access_token);
    session = result;
    return true;
  } catch (caught) {
    mount(root, h("div.auth", {},
      h("div.card.stack", {},
        h("div.note.bad", {}, caught.message),
        h("button.btn", { onclick: () => go("login") }, "Back to sign in"))));
    return "handled";
  }
}

capabilities = await api.health().catch(() => capabilities);

const googleOutcome = await completeGoogle();
if (googleOutcome !== "handled") {
  // A stored token may have expired while the tab was closed, so it is
  // checked against the server before any screen claims someone is signed in.
  if (!session && token.get()) {
    session = await api.me().catch(() => {
      token.set(null);
      return null;
    });
  }
  render();
}
