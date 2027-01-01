import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { AlertDetail } from "@/lib/api/types";
import { setPending } from "@/lib/browser/pending-decision";
import { AlertDecision } from "./alert-decision";

const refresh = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ refresh, push: vi.fn() }) }));
vi.mock("next/link", () => ({
  default: ({ href, children, ...rest }: { href: string; children: React.ReactNode }) => (
    <a href={href} {...rest}>
      {children}
    </a>
  ),
}));

const base: AlertDetail = {
  id: 42,
  company_id: 7,
  company_name: "Nimbara Systems",
  state: "awaiting_review",
  proposed_status: "prepare_backup",
  summary: "Layoffs reported.",
  students_affected: 24,
  created_at: "2027-01-01T04:00:00Z",
  updated_at: "2027-01-01T04:00:00Z",
  what_changed: "A report says roles were cut.",
  counter_arguments: ["The company says offers stand."],
  evidence: [],
  email_to: "hr@nimbara-systems.example",
  email_subject: "Please confirm joining dates",
  email_body: "Dear team,\n\nPlease confirm.",
  backup_leads: [],
  decision_pending: false,
  error: null,
};
/** The same alert once the officer has decided and the backend has not yet acted. */
const decided: AlertDetail = { ...base, decision_pending: true };

type Call = { method: string; url: string; body: unknown };
let calls: Call[];
/** Answers for each request, in order of arrival per "METHOD url". A function is called every time. */
let routes: Record<string, (() => Response) | Response[]>;

const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

beforeEach(() => {
  calls = [];
  routes = {};
  refresh.mockClear();
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const method = init?.method ?? "GET";
      const url = String(input);
      calls.push({ method, url, body: typeof init?.body === "string" ? JSON.parse(init.body) : undefined });
      const route = routes[`${method} ${url}`];
      if (!route) return json(500, { message: `No answer set up for ${method} ${url}` });
      if (typeof route === "function") return route();
      return route.length > 1 ? (route.shift() as Response) : (route[0] as Response).clone();
    }),
  );
});

const posts = () => calls.filter((call) => call.method === "POST");
const sendButton = () => screen.getByRole("button", { name: "Approve and send" });

describe("reviewing an alert", () => {
  it("shows the drafted email in editable fields", () => {
    render(<AlertDecision alert={base} />);
    expect(screen.getByLabelText(/^To/)).toHaveValue("hr@nimbara-systems.example");
    expect(screen.getByLabelText("Subject")).toHaveValue("Please confirm joining dates");
    expect(screen.getByLabelText("Message")).toHaveValue("Dear team,\n\nPlease confirm.");
    expect(screen.getByText("Nothing is sent until you approve it.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Reject this email" })).toBeEnabled();
    expect(screen.getByRole("button", { name: "Dismiss alert" })).toBeEnabled();
  });

  it("asks for confirmation, naming the company and the address, before anything is sent", async () => {
    const user = userEvent.setup();
    render(<AlertDecision alert={base} />);

    await user.click(sendButton());

    const dialog = screen.getByRole("dialog", { name: "Send this email to the company?" });
    expect(within(dialog).getByText("Nimbara Systems")).toBeInTheDocument();
    expect(within(dialog).getByText("hr@nimbara-systems.example")).toBeInTheDocument();
    expect(within(dialog).getByText(/Please confirm joining dates/)).toBeInTheDocument();
    expect(within(dialog).getByText(/cannot be taken back/)).toBeInTheDocument();
    expect(calls).toHaveLength(0);
  });

  it("sends nothing when the officer goes back", async () => {
    const user = userEvent.setup();
    render(<AlertDecision alert={base} />);

    await user.click(sendButton());
    await user.click(screen.getByRole("button", { name: "Go back" }));

    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(calls).toHaveLength(0);
    expect(sendButton()).toBeEnabled();
  });

  it("approves the untouched draft, waits, then shows the email as sent", async () => {
    const user = userEvent.setup();
    routes["POST /api/alerts/42/decision"] = [json(200, decided)];
    // The backend still says "awaiting review" on the first check, then "email sent".
    routes["GET /api/alerts/42"] = [json(200, decided), json(200, { ...base, state: "email_sent", updated_at: "2027-01-01T04:05:00Z" })];
    render(<AlertDecision alert={base} pollMs={20} />);

    await user.click(sendButton());
    await user.click(screen.getByRole("button", { name: "Yes, send the email" }));

    expect(await screen.findByText("Sending the email…")).toBeInTheDocument();
    expect(posts()).toEqual([{ method: "POST", url: "/api/alerts/42/decision", body: { decision: "approve" } }]);
    // The buttons are gone while we wait, so the email cannot be sent twice.
    expect(screen.queryByRole("button", { name: "Approve and send" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Reject this email" })).not.toBeInTheDocument();

    expect(await screen.findByText("Email sent to the company")).toBeInTheDocument();
    expect(screen.getByText("1 Jan 2027, 9:35 am")).toBeInTheDocument();
    expect(screen.queryByText("Sending the email…")).not.toBeInTheDocument();
    expect(window.sessionStorage.getItem("alert-decision:42")).toBeNull();
    expect(refresh).toHaveBeenCalled();

    // Once sent, it stops asking.
    const checks = calls.filter((call) => call.method === "GET").length;
    await new Promise((resolve) => setTimeout(resolve, 80));
    expect(calls.filter((call) => call.method === "GET")).toHaveLength(checks);
  });

  it("sends the edited recipient, subject and message as an edit", async () => {
    const user = userEvent.setup();
    routes["POST /api/alerts/42/decision"] = [json(200, decided)];
    routes["GET /api/alerts/42"] = [json(200, base)];
    render(<AlertDecision alert={base} pollMs={10_000} />);

    const to = screen.getByLabelText(/^To/);
    await user.clear(to);
    await user.type(to, "campus@nimbara-systems.example");
    await user.type(screen.getByLabelText("Subject"), " (urgent)");
    await user.type(screen.getByLabelText("Message"), " Thank you.");
    await user.click(sendButton());
    const dialog = screen.getByRole("dialog");
    expect(within(dialog).getByText("campus@nimbara-systems.example")).toBeInTheDocument();
    await user.click(within(dialog).getByRole("button", { name: "Yes, send the email" }));

    await screen.findByText("Sending the email…");
    expect(posts()[0]?.body).toEqual({
      decision: "edit",
      email_to: "campus@nimbara-systems.example",
      email_subject: "Please confirm joining dates (urgent)",
      email_body: "Dear team,\n\nPlease confirm. Thank you.",
    });
    expect(screen.getByText("campus@nimbara-systems.example")).toBeInTheDocument();
  });

  it("will not open the confirmation without a valid recipient", async () => {
    const user = userEvent.setup();
    render(<AlertDecision alert={{ ...base, email_to: null }} />);

    expect(screen.getByText(/could not find an HR address/)).toBeInTheDocument();
    await user.click(sendButton());
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    const to = screen.getByLabelText(/^To/);
    expect(to).toBeInvalid();
    expect(to).toHaveAccessibleDescription(/Enter the email address/);
    expect(to).toHaveFocus();

    await user.type(to, "not-an-address");
    await user.click(sendButton());
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(screen.getByText("This does not look like an email address.")).toBeInTheDocument();
    expect(calls).toHaveLength(0);
  });

  it("shows field errors that come back from the server and keeps the form open", async () => {
    const user = userEvent.setup();
    routes["POST /api/alerts/42/decision"] = [
      json(422, { message: "Some details need fixing.", fields: { email_to: "This address was refused.", email_body: "Message is too long." } }),
    ];
    render(<AlertDecision alert={base} />);

    await user.click(sendButton());
    await user.click(screen.getByRole("button", { name: "Yes, send the email" }));

    expect(await screen.findByText("This address was refused.")).toBeInTheDocument();
    expect(screen.getByText("Message is too long.")).toBeInTheDocument();
    expect(screen.getByRole("alert")).toHaveTextContent("Some details need fixing.");
    expect(screen.getByLabelText(/^To/)).toBeInvalid();
    expect(screen.getByLabelText("Message")).toBeInvalid();
    expect(sendButton()).toBeEnabled();
    expect(window.sessionStorage.getItem("alert-decision:42")).toBeNull();
  });

  it("rejects without a confirmation step and without sending email fields", async () => {
    const user = userEvent.setup();
    routes["POST /api/alerts/42/decision"] = [json(200, decided)];
    routes["GET /api/alerts/42"] = [json(200, { ...base, state: "rejected" })];
    render(<AlertDecision alert={base} pollMs={20} />);

    await user.click(screen.getByRole("button", { name: "Reject this email" }));

    expect(posts()).toEqual([{ method: "POST", url: "/api/alerts/42/decision", body: { decision: "reject" } }]);
    expect(await screen.findByText("Email not sent")).toBeInTheDocument();
    expect(screen.getByText(/Nothing went to the company/)).toBeInTheDocument();
  });

  it("dismisses with an optional note", async () => {
    const user = userEvent.setup();
    routes["POST /api/alerts/42/dismiss"] = [json(200, { ...base, state: "dismissed" })];
    render(<AlertDecision alert={base} />);

    await user.click(screen.getByRole("button", { name: "Dismiss alert" }));
    await user.type(screen.getByLabelText(/Why are you dismissing this/), "Different company");
    await user.click(screen.getByRole("button", { name: "Dismiss without sending" }));

    expect(await screen.findByText("Alert dismissed")).toBeInTheDocument();
    expect(posts()).toEqual([{ method: "POST", url: "/api/alerts/42/dismiss", body: { note: "Different company" } }]);
    expect(screen.queryByRole("button", { name: "Approve and send" })).not.toBeInTheDocument();
  });

  it("lets the officer change their mind about dismissing", async () => {
    const user = userEvent.setup();
    render(<AlertDecision alert={base} />);
    await user.click(screen.getByRole("button", { name: "Dismiss alert" }));
    await user.click(screen.getByRole("button", { name: "Keep alert" }));
    expect(screen.queryByLabelText(/Why are you dismissing this/)).not.toBeInTheDocument();
    expect(calls).toHaveLength(0);
  });

  it("shows a message when the decision could not be saved", async () => {
    const user = userEvent.setup();
    routes["POST /api/alerts/42/decision"] = [json(409, { message: "A decision was already recorded for this alert." })];
    render(<AlertDecision alert={base} />);

    await user.click(screen.getByRole("button", { name: "Reject this email" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("A decision was already recorded for this alert.");
    expect(sendButton()).toBeEnabled();
  });
});

describe("after a decision", () => {
  it("still shows 'sending' after a reload while the backend catches up", async () => {
    setPending(42, { kind: "send", to: "hr@nimbara-systems.example", at: Date.now() });
    routes["GET /api/alerts/42"] = [json(200, decided)];
    render(<AlertDecision alert={decided} pollMs={10_000} />);

    expect(await screen.findByText("Sending the email…")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Approve and send" })).not.toBeInTheDocument();
  });

  it("says so when sending takes longer than usual", async () => {
    setPending(42, { kind: "send", to: null, at: Date.now() });
    routes["GET /api/alerts/42"] = [json(200, decided)];
    render(<AlertDecision alert={decided} pollMs={10_000} slowAfterMs={20} />);
    expect(await screen.findByText(/taking longer than usual/)).toBeInTheDocument();
  });

  it("forgets an old remembered decision and offers the buttons again", async () => {
    setPending(42, { kind: "send", to: null, at: Date.now() - 60 * 60 * 1000 });
    render(<AlertDecision alert={base} />);
    expect(await screen.findByRole("button", { name: "Approve and send" })).toBeInTheDocument();
  });

  it("hides the buttons when the decision was made in another tab or on another device", async () => {
    routes["GET /api/alerts/42"] = [json(200, decided)];
    render(<AlertDecision alert={decided} pollMs={10_000} />);
    expect(screen.getByText("A decision is being carried out")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Approve and send" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Reject this email" })).not.toBeInTheDocument();
  });

  it("reopens the form with the reason when a decision could not be carried out", async () => {
    setPending(42, { kind: "send", to: null, at: Date.now() });
    const reopened: AlertDetail = { ...base, error: "No recipient address. Edit the email to add the HR address." };
    routes["GET /api/alerts/42"] = [json(200, reopened)];
    render(<AlertDecision alert={decided} pollMs={20} />);

    expect(await screen.findByText("The last decision was not carried out")).toBeInTheDocument();
    expect(screen.getByText(/No recipient address/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Approve and send" })).toBeInTheDocument();
    expect(window.sessionStorage.getItem("alert-decision:42")).toBeNull();
  });

  it("shows the sent email, with no buttons, once the email has gone", () => {
    render(<AlertDecision alert={{ ...base, state: "email_sent" }} />);
    expect(screen.getByText("Email sent to the company")).toBeInTheDocument();
    expect(screen.getByText("hr@nimbara-systems.example")).toBeInTheDocument();
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
    expect(calls).toHaveLength(0);
  });

  it("keeps checking while information is still being gathered, then offers the review", async () => {
    const checking: AlertDetail = { ...base, state: "investigating", email_to: null, email_subject: null, email_body: null };
    routes["GET /api/alerts/42"] = [json(200, checking), json(200, base)];
    render(<AlertDecision alert={checking} pollMs={20} />);

    expect(screen.getByText("Still checking")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Approve and send" })).not.toBeInTheDocument();

    expect(await screen.findByRole("button", { name: "Approve and send" })).toBeInTheDocument();
    expect(screen.getByLabelText("Subject")).toHaveValue("Please confirm joining dates");
  });

  it("explains what to do when the alert failed", () => {
    render(<AlertDecision alert={{ ...base, state: "failed" }} />);
    expect(screen.getByText("This did not finish")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Open the company page" })).toHaveAttribute("href", "/companies/7");
  });

  it("keeps waiting when a check for updates fails", async () => {
    setPending(42, { kind: "send", to: null, at: Date.now() });
    routes["GET /api/alerts/42"] = () => json(502, { message: "down" });
    render(<AlertDecision alert={decided} pollMs={20} />);
    expect(await screen.findByText(/could not check for an update/)).toBeInTheDocument();
    expect(screen.getByText("Sending the email…")).toBeInTheDocument();
    await waitFor(() => expect(calls.filter((call) => call.method === "GET").length).toBeGreaterThan(1));
  });
});
