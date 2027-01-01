import type { Metadata } from "next";
import { Icon } from "@/components/icons";
import { Notice, PageHeader, Section } from "@/components/ui";
import { UploadForm } from "@/components/upload-form";

export const metadata: Metadata = { title: "Upload sheet" };

const COLUMNS = [
  { name: "company", required: true, what: "Company name", example: "Example Company Pvt Ltd" },
  { name: "role", required: true, what: "Job title offered", example: "Software Engineer" },
  { name: "students", required: true, what: "How many students hold this offer", example: "12" },
  { name: "joining_date", required: true, what: "Joining date, as 2027-07-01 or 01/07/2027", example: "01/07/2027" },
  { name: "domain", required: false, what: "Company website", example: "example.com" },
  { name: "careers_url", required: false, what: "Link to the company's careers page", example: "https://example.com/careers" },
  { name: "hr_email", required: false, what: "The company's HR contact, used for the email you approve", example: "campus@example.com" },
];

export default function UploadPage() {
  return (
    <div className="max-w-3xl">
      <PageHeader
        title="Upload your offer sheet"
        intro="One row for each company and role. You can upload again whenever offers change."
      />

      <Notice tone="info" title="No student names are needed or accepted">
        We only need the number of students for each role. Please remove any columns with student names, roll numbers,
        phone numbers or email addresses before you upload. Only the six columns listed below are read.
      </Notice>

      <div className="mt-5">
        <UploadForm />
      </div>

      <Section
        id="columns"
        title="What the sheet needs"
        intro="The first row must hold these column names. Capital letters do not matter, and extra columns are ignored."
        aside={
          <a href="/offer-sheet-template.csv" download className="btn btn-secondary">
            <Icon name="file" className="size-4" />
            Download a template (.csv)
          </a>
        }
      >
        <div className="card overflow-x-auto">
          <table className="w-full text-left text-sm">
            <caption className="sr-only">Columns in the offer sheet</caption>
            <thead className="border-b border-slate-200 bg-slate-50">
              <tr>
                <th scope="col" className="px-4 py-2 font-semibold">Column name</th>
                <th scope="col" className="px-4 py-2 font-semibold">Needed?</th>
                <th scope="col" className="px-4 py-2 font-semibold">What goes in it</th>
                <th scope="col" className="hidden px-4 py-2 font-semibold sm:table-cell">Example</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-200">
              {COLUMNS.map((column) => (
                <tr key={column.name} className="align-top">
                  <th scope="row" className="px-4 py-2 font-mono text-sm font-semibold">{column.name}</th>
                  <td className="px-4 py-2">{column.required ? "Required" : "Optional"}</td>
                  <td className="px-4 py-2">{column.what}</td>
                  <td className="hidden px-4 py-2 break-all text-slate-700 sm:table-cell">{column.example}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Section>
    </div>
  );
}
