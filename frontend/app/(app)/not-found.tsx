import { EmptyState } from "@/components/ui";

export default function NotFound() {
  return (
    <EmptyState icon="unknown" title="We could not find that" action={{ href: "/", label: "Go to the dashboard" }}>
      <p>It may have been removed, or the link may be wrong.</p>
    </EmptyState>
  );
}
