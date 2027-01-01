import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { Officer } from "@/lib/api/types";
import type { Loaded } from "@/lib/server/api";
import AccountPage from "./page";

const state = vi.hoisted(() => ({ me: null as unknown, mock: false }));

vi.mock("@/lib/server/api", () => ({ load: async () => state.me }));
vi.mock("@/lib/server/config", () => ({ isMock: () => state.mock }));

const OFFICER = { id: "1", email: "officer@college.example", name: "Asha Rao", college_id: "c1", college_name: "Example College" };

beforeEach(() => {
  state.me = { ok: true, data: OFFICER as unknown as Officer } satisfies Loaded<Officer>;
  state.mock = false;
});

describe("account page", () => {
  it("shows who is signed in", async () => {
    render(await AccountPage());
    expect(screen.getByText("Asha Rao")).toBeInTheDocument();
    expect(screen.getByText("officer@college.example")).toBeInTheDocument();
    expect(screen.getByText("Example College")).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("says so when the details could not be loaded, and keeps the password form", async () => {
    state.me = { ok: false, status: 503, message: "Something went wrong on our side. Please try again in a moment." } satisfies Loaded<Officer>;
    render(await AccountPage());

    const alert = screen.getByRole("alert");
    expect(alert).toHaveTextContent("We could not load this");
    expect(alert).toHaveTextContent("Something went wrong on our side. Please try again in a moment.");
    expect(screen.getByRole("link", { name: "Try again" })).toHaveAttribute("href", "/account");
    expect(screen.getByRole("heading", { name: "Signed in as" })).toBeInTheDocument();
    expect(screen.queryByText("Asha Rao")).not.toBeInTheDocument();

    expect(screen.getByLabelText("Current password")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Change password" })).toBeEnabled();
  });

  it("tells a sample-data visitor that a changed password is really used", async () => {
    state.mock = true;
    render(await AccountPage());
    expect(screen.getByText(/If you change it, sign in with the new one from then on\./)).toBeInTheDocument();
    expect(screen.queryByText(/not really changed/)).not.toBeInTheDocument();
  });
});
