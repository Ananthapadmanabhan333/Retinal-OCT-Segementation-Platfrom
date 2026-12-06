import { Link } from "react-router";
import { Page } from "@/components/AppShell";
import { Button, EmptyState } from "@/components/ui";

export function NotFoundPage() {
  return (
    <Page>
      <div className="py-12">
        <EmptyState
          title="Page not found"
          action={
            <Link to="/">
              <Button variant="primary">Return to Dashboard</Button>
            </Link>
          }
        >
          The requested DICNN route does not exist or has moved.
        </EmptyState>
      </div>
    </Page>
  );
}
