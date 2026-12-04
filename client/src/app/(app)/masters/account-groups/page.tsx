import { ListTree } from "lucide-react";

import { BooksHeader, Card, EmptyPanel } from "@/components/books/page-parts";

/** Placeholder: plan 0015 B-FE2 replaces it. */
export default function AccountGroupsPage() {
  return (
    <div className="space-y-5">
      <BooksHeader eyebrow="Masters" title="Account groups" />
      <Card>
        <EmptyPanel icon={ListTree} title="Coming in this release">
          This page isn&apos;t ready yet.
        </EmptyPanel>
      </Card>
    </div>
  );
}
