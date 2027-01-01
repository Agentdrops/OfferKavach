import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { UploadResult } from "@/lib/api/types";
import { MAX_UPLOAD_BYTES } from "@/lib/upload-limit";
import { UploadForm } from "./upload-form";

const refresh = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ refresh }) }));
vi.mock("next/link", () => ({
  default: ({ href, children, ...rest }: { href: string; children: React.ReactNode }) => (
    <a href={href} {...rest}>
      {children}
    </a>
  ),
}));

let answer: Response;
let sent: number;

beforeEach(() => {
  sent = 0;
  vi.stubGlobal(
    "fetch",
    vi.fn(async () => {
      sent += 1;
      return answer;
    }),
  );
});
afterEach(() => vi.unstubAllGlobals());

const sheet = (bytes = 40) => new File([new Uint8Array(bytes)], "offers.csv", { type: "text/csv" });
const picker = () => screen.getByLabelText(/Drag your sheet here/);

async function upload(result: Partial<UploadResult>) {
  const user = userEvent.setup();
  const body = { companies_created: 0, offers_created: 0, rows_skipped: 0, errors: [], ...result };
  answer = new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
  render(<UploadForm />);
  await user.upload(picker(), sheet());
  await user.click(screen.getByRole("button", { name: "Upload sheet" }));
  const heading = await screen.findByRole("heading", { level: 2 });
  return within(heading.closest('[role="status"]') as HTMLElement);
}

describe("upload result", () => {
  it("reports an upload that only changed student numbers as a success", async () => {
    const result = await upload({ offers_updated: 2 });
    expect(result.getByRole("heading", { name: "Sheet uploaded" })).toBeInTheDocument();
    expect(result.queryByText(/Nothing was added/)).not.toBeInTheDocument();
    expect(result.getByText("2 existing offers updated with a new number of students")).toBeInTheDocument();
    expect(result.getByText("0 offers added")).toBeInTheDocument();
    // No new company was added, so nothing is said about checking new companies.
    expect(result.queryByText(/started checking the new companies/)).not.toBeInTheDocument();
  });

  it("uses the singular for one updated offer, next to what was added", async () => {
    const result = await upload({ companies_created: 1, offers_created: 3, offers_updated: 1 });
    expect(result.getByRole("heading", { name: "Sheet uploaded" })).toBeInTheDocument();
    expect(result.getByText("3 offers added")).toBeInTheDocument();
    expect(result.getByText("1 new company added")).toBeInTheDocument();
    expect(result.getByText("1 existing offer updated with a new number of students")).toBeInTheDocument();
    expect(result.getByText(/started checking the new companies/)).toBeInTheDocument();
  });

  it("says nothing changed only when nothing was added or updated", async () => {
    const result = await upload({ offers_updated: 0, rows_skipped: 1, errors: [{ row: 2, message: "Role is missing." }] });
    expect(result.getByRole("heading", { name: "Nothing was added or changed" })).toBeInTheDocument();
    expect(screen.getByRole("cell", { name: "Role is missing." })).toBeInTheDocument();
  });

  it("does not claim zero updates when an older backend sends no count", async () => {
    const added = await upload({ companies_created: 1, offers_created: 1 });
    expect(added.getByRole("heading", { name: "Sheet uploaded" })).toBeInTheDocument();
    expect(added.queryByText(/existing offers? updated/)).not.toBeInTheDocument();
    expect(added.getByText(/number of students on existing offers may have been updated/)).toBeInTheDocument();
  });

  it("does not say nothing changed when an older backend sends no count and adds nothing", async () => {
    // An older backend changes student numbers on existing offers and does not report it.
    const unknown = await upload({});
    expect(unknown.getByRole("heading", { name: "Nothing new was added" })).toBeInTheDocument();
    expect(unknown.queryByText(/Nothing was added or changed/)).not.toBeInTheDocument();
    expect(unknown.queryByText(/0 existing offers updated/)).not.toBeInTheDocument();
    expect(unknown.getByText(/number of students on existing offers may have been updated/)).toBeInTheDocument();
  });
});

describe("file size", () => {
  it("states the 5 MB limit", () => {
    render(<UploadForm />);
    expect(screen.getByText(".csv or .xlsx, up to 5 MB")).toBeInTheDocument();
  });

  it("refuses a file over 5 MB before sending it", async () => {
    const user = userEvent.setup();
    render(<UploadForm />);
    await user.upload(picker(), sheet(MAX_UPLOAD_BYTES + 1));
    expect(screen.getByRole("alert")).toHaveTextContent("This file is larger than 5 MB.");
    expect(screen.getByRole("button", { name: "Upload sheet" })).toBeDisabled();
    expect(sent).toBe(0);
  });

  it("accepts a file of exactly 5 MB", async () => {
    const user = userEvent.setup();
    render(<UploadForm />);
    await user.upload(picker(), sheet(MAX_UPLOAD_BYTES));
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(screen.getByText("(5.0 MB)")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Upload sheet" })).toBeEnabled();
  });
});
