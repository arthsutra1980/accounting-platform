/**
 * Plan 0008 UX.3: a refusal the inbox handles (and explains in the UI) must
 * not hit console.error — in dev that raises the Next overlay's "Issue"
 * badge. Unexpected failures still do.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { saveFailure } from "@/lib/ocr-edit";
import { actionFailure } from "@/lib/inbox-actions";
import { bridgeWithReview, postWithReason } from "@/lib/bridge";
import { useBatch } from "@/lib/store/batch";
import {
  bridgeDocument,
  discardDocument,
  putExtraction,
  requeueDocument,
} from "./index";

let error: ReturnType<typeof vi.spyOn>;

/** Every request gets this reply. */
function reply(status: number, body: unknown) {
  vi.stubGlobal(
    "fetch",
    async () => new Response(JSON.stringify(body), { status })
  );
}

async function failure(p: Promise<unknown>): Promise<unknown> {
  try {
    await p;
  } catch (err) {
    return err;
  }
  throw new Error("expected the request to fail");
}

beforeEach(() => {
  useBatch.getState().clear();
  error = vi.spyOn(console, "error").mockImplementation(() => {});
});
afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("handled refusals are not console errors", () => {
  it("409 duplicate on save", async () => {
    reply(409, {
      detail: {
        code: "duplicate",
        original: { id: "doc-0", filename: "first.pdf" },
      },
    });
    const err = await failure(putExtraction("doc-1", [{}]));
    expect(saveFailure(err).kind).toBe("duplicate");
    expect(error).not.toHaveBeenCalled();
  });

  it("422 identity_required on save", async () => {
    reply(422, { detail: { code: "identity_required", message: "Need both." } });
    const err = await failure(putExtraction("doc-1", [{}]));
    expect(saveFailure(err).kind).toBe("identity_required");
    expect(error).not.toHaveBeenCalled();
  });

  it("409 still_processing on discard and re-queue", async () => {
    reply(409, {
      detail: { code: "still_processing", retry_after_seconds: 120 },
    });
    const discard = await failure(discardDocument("doc-1"));
    const requeue = await failure(requeueDocument("doc-1"));
    expect(actionFailure(discard, "discard")).toMatch(/still being read/);
    expect(actionFailure(requeue, "requeue")).toMatch(/still being read/);
    expect(error).not.toHaveBeenCalled();
  });

  it("404 / wrong-status 409 on an action", async () => {
    reply(404, { detail: "Document not found" });
    await failure(discardDocument("doc-1"));
    reply(409, { detail: "a 'bridged' document cannot be re-queued" });
    await failure(requeueDocument("doc-1"));
    expect(error).not.toHaveBeenCalled();
  });

  it("a bridge refusal (e.g. GSTR-2A)", async () => {
    reply(409, { detail: "GSTR-2A documents are reconciliation-only" });
    const out = await bridgeWithReview("doc-1");
    expect(out.kind).toBe("refused");
    reply(422, { detail: "not reviewed" });
    await failure(bridgeDocument("doc-1"));
    expect(error).not.toHaveBeenCalled();
  });

  it("a post refusal (locked period)", async () => {
    reply(409, { detail: "period is locked" });
    await expect(postWithReason("v-1")).rejects.toThrow(/period is locked/);
    expect(error).not.toHaveBeenCalled();
  });
});

describe("unexpected failures are still console errors", () => {
  it("a 500 on save", async () => {
    reply(500, { detail: "boom" });
    const err = await failure(putExtraction("doc-1", [{}]));
    expect(saveFailure(err).kind).toBe("other");
    expect(error).toHaveBeenCalledTimes(1);
  });

  it("a 403 on an action", async () => {
    reply(403, { detail: "forbidden" });
    await failure(requeueDocument("doc-1"));
    expect(error).toHaveBeenCalledTimes(1);
  });

  it("a network error", async () => {
    vi.stubGlobal("fetch", async () => {
      throw new TypeError("Failed to fetch");
    });
    await failure(discardDocument("doc-1"));
    expect(error).toHaveBeenCalledTimes(1);
  });
});
