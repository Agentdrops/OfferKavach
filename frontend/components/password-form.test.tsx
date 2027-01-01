import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { PasswordForm } from "./password-form";

type Call = { method: string; url: string; body: unknown };
let calls: Call[];
let answer: () => Response;

const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

beforeEach(() => {
  calls = [];
  answer = () => new Response(null, { status: 204 });
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      calls.push({ method: init?.method ?? "GET", url: String(input), body: JSON.parse(String(init?.body)) });
      return answer();
    }),
  );
});
afterEach(() => vi.unstubAllGlobals());

const current = () => screen.getByLabelText("Current password");
const next = () => screen.getByLabelText("New password");
const confirm = () => screen.getByLabelText("Confirm new password");
const save = () => screen.getByRole("button", { name: "Change password" });

async function fill(user: ReturnType<typeof userEvent.setup>, values: { current?: string; next?: string; confirm?: string }) {
  if (values.current) await user.type(current(), values.current);
  if (values.next) await user.type(next(), values.next);
  if (values.confirm) await user.type(confirm(), values.confirm);
}

describe("changing the password", () => {
  it("labels the three fields for people and for password managers", () => {
    render(<PasswordForm email="officer@college.example" />);
    expect(current()).toHaveAttribute("type", "password");
    expect(current()).toHaveAttribute("autocomplete", "current-password");
    expect(next()).toHaveAttribute("autocomplete", "new-password");
    expect(confirm()).toHaveAttribute("autocomplete", "new-password");
    expect(next()).toHaveAccessibleDescription(/At least 10 characters/);
  });

  it("asks for every field before sending anything", async () => {
    const user = userEvent.setup();
    render(<PasswordForm />);
    await user.click(save());

    expect(current()).toHaveAccessibleDescription(/Enter your current password\./);
    expect(next()).toHaveAccessibleDescription(/Enter a new password\./);
    expect(confirm()).toHaveAccessibleDescription(/Enter the new password again\./);
    expect(current()).toBeInvalid();
    await waitFor(() => expect(current()).toHaveFocus());
    expect(calls).toHaveLength(0);
  });

  it("catches a short, unchanged or mistyped new password before sending", async () => {
    const user = userEvent.setup();
    render(<PasswordForm />);

    await fill(user, { current: "old-password", next: "123456789", confirm: "123456789" });
    await user.click(save());
    expect(next()).toHaveAccessibleDescription(/Use at least 10 characters\./);
    await waitFor(() => expect(next()).toHaveFocus());

    await user.clear(next());
    await user.clear(confirm());
    await fill(user, { next: "old-password", confirm: "old-password" });
    await user.click(save());
    expect(next()).toHaveAccessibleDescription(/different from your current one/);

    await user.clear(next());
    await user.clear(confirm());
    await fill(user, { next: "a-longer-password", confirm: "a-longer-passwrod" });
    await user.click(save());
    expect(next()).toBeValid();
    expect(confirm()).toHaveAccessibleDescription(/The two new passwords do not match\./);
    expect(calls).toHaveLength(0);
  });

  it("sends only the current and new password, then confirms and clears the form", async () => {
    const user = userEvent.setup();
    render(<PasswordForm />);
    await fill(user, { current: "old-password", next: "a-longer-password", confirm: "a-longer-password" });
    await user.click(save());

    const status = await screen.findByRole("status");
    expect(status).toHaveTextContent("Your password has been changed");
    expect(calls).toEqual([
      { method: "POST", url: "/api/auth/password", body: { current_password: "old-password", new_password: "a-longer-password" } },
    ]);
    expect(current()).toHaveValue("");
    expect(next()).toHaveValue("");
    expect(confirm()).toHaveValue("");
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("shows a wrong current password on that field and keeps what was typed", async () => {
    const user = userEvent.setup();
    answer = () => json(422, { message: "Some details need fixing.", fields: { current_password: "That is not your current password. Check it and try again." } });
    render(<PasswordForm />);
    await fill(user, { current: "wrong-password", next: "a-longer-password", confirm: "a-longer-password" });
    await user.click(save());

    await waitFor(() => expect(current()).toHaveAccessibleDescription(/That is not your current password/));
    expect(current()).toBeInvalid();
    await waitFor(() => expect(current()).toHaveFocus());
    expect(next()).toHaveValue("a-longer-password");
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
    expect(save()).toBeEnabled();
  });

  it("shows the backend's message for the new password on that field", async () => {
    const user = userEvent.setup();
    answer = () => json(422, { message: "Some details need fixing.", fields: { new_password: "Choose a password that is harder to guess." } });
    render(<PasswordForm />);
    await fill(user, { current: "old-password", next: "a-longer-password", confirm: "a-longer-password" });
    await user.click(save());
    await waitFor(() => expect(next()).toHaveAccessibleDescription(/harder to guess/));
  });

  it("shows a general message when the problem is not about one field", async () => {
    const user = userEvent.setup();
    answer = () => json(500, { message: "Something went wrong on our side. Please try again in a moment." });
    render(<PasswordForm />);
    await fill(user, { current: "old-password", next: "a-longer-password", confirm: "a-longer-password" });
    await user.click(save());

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Your password was not changed");
    expect(alert).toHaveTextContent("Something went wrong on our side.");
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
  });

  it("removes an earlier success message when the next attempt fails", async () => {
    const user = userEvent.setup();
    render(<PasswordForm />);
    await fill(user, { current: "old-password", next: "a-longer-password", confirm: "a-longer-password" });
    await user.click(save());
    await screen.findByRole("status");

    await user.click(save());
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
    expect(current()).toHaveAccessibleDescription(/Enter your current password\./);
  });
});
