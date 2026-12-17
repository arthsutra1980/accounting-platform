import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import * as api from "@/lib/api";
import * as auth from "@/lib/api/auth";
import type { AuthMe, DocumentRow } from "@/lib/api/auth-types";
import { useDocumentDetail, useInboxDocuments } from "@/lib/inbox-queries";
import { button, click, mount, unmount } from "@/test/dom";

import { AuthProvider, useAuth } from "./auth-context";

vi.mock("@/lib/api", async (original) => ({
  ...(await original<typeof import("@/lib/api")>()),
  getDocument: vi.fn(),
}));
vi.mock("@/lib/api/auth", () => ({
  getMe: vi.fn(),
  setActiveCompany: vi.fn(),
  listDocuments: vi.fn(),
}));

const me = (companyId: string): AuthMe => ({
  user: { id: "u", email: "a@b.in", name: "A", status: "active", is_platform_admin: false },
  active: { org_id: "o", company_id: companyId },
  orgs: [
    {
      id: "o",
      name: "O",
      role: "org_admin",
      companies: ["A", "B"].map((id) => ({ id, name: id, role: "org_admin" })),
    },
  ],
});

/** The server's side: a session sees only its own company's documents. */
let session = "A";

function Detail({
  companyId,
  doc,
}: {
  companyId: string;
  doc: DocumentRow;
}) {
  useDocumentDetail(companyId, doc);
  return null;
}

function Probe() {
  const { activeCompany, switchCompany } = useAuth();
  const id = activeCompany?.id ?? null;
  const doc = useInboxDocuments(id).data?.[0];
  return (
    <>
      <button onClick={() => switchCompany("B")}>Switch</button>
      {id && doc && <Detail key={doc.id} companyId={id} doc={doc} />}
    </>
  );
}

beforeEach(() => {
  session = "A";
  vi.mocked(auth.getMe).mockResolvedValue(me("A"));
  vi.mocked(auth.setActiveCompany).mockImplementation(async (id) => {
    session = id;
    return me(id);
  });
  vi.mocked(auth.listDocuments).mockImplementation(async () => [
    { id: `doc-${session}`, status: "extracted", vouchers: [] } as never,
  ]);
  vi.mocked(api.getDocument)
    .mockReset()
    .mockImplementation(async (id) => ({ id }) as never);
});
afterEach(() => unmount());

describe("switching company (D-013)", () => {
  it("never asks for the previous company's document again", async () => {
    await mount(
      <AuthProvider>
        <Probe />
      </AuthProvider>
    );
    await click(button("Switch"));
    expect(vi.mocked(api.getDocument).mock.calls.map((c) => c[0])).toEqual([
      "doc-A",
      "doc-B",
    ]);
  });
});
