import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { CheckNowButton } from "./check-now-button";

const refresh = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ refresh }) }));

const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

let answer: () => Response;
let requests: string[];

beforeEach(() => {
  refresh.mockClear();
  requests = [];
  answer = () => json(202, { job: {} });
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      requests.push(`${init?.method ?? "GET"} ${String(input)}`);
      return answer();
    }),
  );
});

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

const idle = () => screen.queryByRole("button", { name: "Check now" });
const busy = () => screen.queryByRole("button", { name: "Checking now…" });

describe("check now", () => {
  it("can be used again once the refreshed page shows the check has finished", async () => {
    const user = userEvent.setup();
    const { rerender } = render(<CheckNowButton companyId={7} alreadyChecking={false} />);

    await user.click(screen.getByRole("button", { name: "Check now" }));
    expect(requests).toEqual(["POST /api/companies/7/investigate"]);
    expect(refresh).toHaveBeenCalled();
    // Accepted, but the page has not been refreshed yet: still busy.
    expect(busy()).toBeDisabled();
    expect(screen.getByRole("status")).toHaveTextContent("A fresh check is running.");

    // The refreshed page reports the check in progress...
    rerender(<CheckNowButton companyId={7} alreadyChecking />);
    expect(busy()).toBeDisabled();

    // ...and later that it is over.
    rerender(<CheckNowButton companyId={7} alreadyChecking={false} />);
    expect(idle()).toBeEnabled();
    expect(busy()).not.toBeInTheDocument();
    expect(screen.getByRole("status")).toBeEmptyDOMElement();

    // A second check can be started.
    await user.click(screen.getByRole("button", { name: "Check now" }));
    expect(requests).toHaveLength(2);
    expect(busy()).toBeDisabled();
  });

  it("stops refreshing the page once the check has finished", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    const { rerender } = render(<CheckNowButton companyId={7} alreadyChecking={false} refreshMs={1000} />);

    await user.click(screen.getByRole("button", { name: "Check now" }));
    rerender(<CheckNowButton companyId={7} alreadyChecking refreshMs={1000} />);
    refresh.mockClear();
    act(() => void vi.advanceTimersByTime(3000));
    expect(refresh).toHaveBeenCalledTimes(3);

    rerender(<CheckNowButton companyId={7} alreadyChecking={false} refreshMs={1000} />);
    refresh.mockClear();
    act(() => void vi.advanceTimersByTime(5000));
    expect(refresh).not.toHaveBeenCalled();
  });

  it("frees the button after a while when the page never showed the check running", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    render(<CheckNowButton companyId={7} alreadyChecking={false} refreshMs={1000} refreshForMs={4000} />);

    await user.click(screen.getByRole("button", { name: "Check now" }));
    expect(busy()).toBeDisabled();
    act(() => void vi.advanceTimersByTime(4100));
    expect(idle()).toBeEnabled();
  });

  it("stays busy while a check that was already running goes on", () => {
    render(<CheckNowButton companyId={7} alreadyChecking />);
    expect(busy()).toBeDisabled();
  });

  it("shows why a check could not start and lets the officer try again", async () => {
    const user = userEvent.setup();
    answer = () => json(500, { message: "Something went wrong on our side. Please try again in a moment." });
    render(<CheckNowButton companyId={7} alreadyChecking={false} />);

    await user.click(screen.getByRole("button", { name: "Check now" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Something went wrong on our side.");
    expect(idle()).toBeEnabled();
  });
});
