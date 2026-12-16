/**
 * Signing in, and signing up.
 *
 * One card with two modes rather than two screens, because they differ by a
 * single field and a heading, and because someone who mistyped their address
 * on one should not lose what they typed to reach the other.
 *
 * Whether the sign-up side is offered at all is the server's answer, not a
 * guess made here: a deployment that marks real students hands out accounts
 * rather than letting anyone take one, and in that case the form is absent
 * instead of present and always refused.
 */
import { api, token } from "../api.js";
import { h, mount } from "../dom.js";
import { logoMark, wordmark } from "./home.js";

/** Google's mark, inline, so the button needs no network request to render. */
function googleMark() {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox", "0 0 48 48");
  svg.setAttribute("width", "17");
  svg.setAttribute("height", "17");
  svg.innerHTML =
    '<path fill="#EA4335" d="M24 9.5c3.5 0 6.6 1.2 9 3.6l6.7-6.7C35.6 2.6 30.1 0 24 0 14.6 0 6.5 5.4 2.6 13.2l7.8 6.1C12.3 13.2 17.7 9.5 24 9.5z"/>' +
    '<path fill="#4285F4" d="M46.1 24.5c0-1.6-.1-3.2-.4-4.7H24v9h12.4c-.5 2.9-2.2 5.3-4.7 6.9l7.3 5.7c4.3-3.9 6.8-9.8 6.8-16.9z"/>' +
    '<path fill="#FBBC05" d="M10.4 28.7c-.5-1.4-.8-2.9-.8-4.5s.3-3.1.8-4.5l-7.8-6.1C.9 16.7 0 20.2 0 24s.9 7.3 2.6 10.4l7.8-5.7z"/>' +
    '<path fill="#34A853" d="M24 48c6.1 0 11.3-2 15-5.5l-7.3-5.7c-2 1.4-4.6 2.2-7.7 2.2-6.3 0-11.7-3.7-13.6-8.9l-7.8 5.7C6.5 42.6 14.6 48 24 48z"/>';
  return svg;
}

const MIN_PASSWORD = 10; // Matches the server; the server is the one enforcing it.

export function loginView({
  onSignedIn,
  onGoogle,
  googleAvailable,
  signupAvailable,
  signupDomain,
  onHome,
}) {
  // What the person has typed so far, kept here so switching mode keeps it.
  const typed = { full_name: "", email: "", password: "" };
  let creating = false;
  // Survives a redraw, so switching mode can explain itself.
  let notice = null;

  const card = h("div.card.stack.fade");

  function draw() {
    const problem = h("div", {}, notice ? h("div.note.bad", {}, notice) : null);
    notice = null;
    const label = creating ? "Create account" : "Sign in";
    const submit = h("button.btn.block", { type: "submit" }, label);

    const remember = (event) => {
      typed[event.target.name] = event.target.value;
    };

    const form = h(
      "form.stack",
      {
        onsubmit: async (event) => {
          event.preventDefault();
          const data = new FormData(form);
          submit.disabled = true;
          mount(submit, h("span.spinner"), creating ? "Creating…" : "Signing in…");
          mount(problem);
          try {
            const session = creating
              ? await api.register(data.get("full_name"), data.get("email"), data.get("password"))
              : await api.login(data.get("email"), data.get("password"));
            token.set(session.access_token);
            onSignedIn(session);
          } catch (caught) {
            // An address already taken is a sign-in, not a failure: put them
            // where they meant to be, with the address still filled in and
            // the reason still on screen.
            if (caught.code === "EMAIL_TAKEN") {
              notice = caught.message;
              creating = false;
              draw();
              return;
            }
            mount(problem, h("div.note.bad", {}, caught.message));
            submit.disabled = false;
            mount(submit, label);
          }
        },
      },
      creating
        ? h("label.field", {},
            h("span", {}, "Your name"),
            h("input", {
              type: "text", name: "full_name", required: true, value: typed.full_name,
              autocomplete: "name", placeholder: "Asha Mehta", oninput: remember, autofocus: true,
            }))
        : null,
      h("label.field", {},
        h("span", {}, "Email"),
        h("input", {
          type: "email", name: "email", required: true, value: typed.email,
          autocomplete: "username", placeholder: "teacher@college.edu",
          oninput: remember, autofocus: !creating,
        })),
      h("label.field", {},
        h("span", {}, "Password"),
        h("input", {
          type: "password", name: "password", required: true, value: typed.password,
          minlength: creating ? MIN_PASSWORD : null,
          autocomplete: creating ? "new-password" : "current-password",
          oninput: remember,
        }),
        creating
          ? h("span.hint", {}, `At least ${MIN_PASSWORD} characters.`)
          : null),
      problem,
      submit,
    );

    mount(
      card,
      h("button.brand.as-link", { onclick: onHome }, logoMark("sm"), wordmark()),
      h("div", {},
        h("h1", {}, creating ? "Create your account" : "Sign in"),
        h("p.muted.small", { style: "margin-top:4px" },
          creating
            ? signupDomain
              ? `For ${signupDomain} staff. Your papers and marks stay in your own workspace.`
              : "Your papers, marks and history are saved to your own workspace."
            : "Marking is proposed by AI and decided by you.")),
      googleAvailable
        ? [
            h("button.btn.ghost.block", { type: "button", onclick: onGoogle },
              googleMark(), creating ? "Sign up with Google" : "Continue with Google"),
            h("div.divider", {}, h("span", {}, "or")),
          ]
        : null,
      form,
      signupAvailable
        ? h("p.muted.small.centred", {},
            creating ? "Already have an account? " : "New here? ",
            h("button.as-link", {
              type: "button",
              onclick: () => { creating = !creating; draw(); },
            }, creating ? "Sign in" : "Create an account"))
        : null,
    );
  }

  draw();
  return h("div.auth", {}, card);
}
