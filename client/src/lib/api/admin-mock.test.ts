/** Plan 0023 AC8: the dev mock resolves limits as the server should. */
import { beforeEach, describe, expect, it } from "vitest";

import { GIB } from "../storage";
import { adminMock } from "./admin-mock";

beforeEach(() => adminMock.reset());

describe("admin mock storage", () => {
  it("follows default → custom → unlimited", async () => {
    const limit = async () => (await adminMock.companyStorage()).limit_bytes;
    expect(await limit()).toBeNull();
    await adminMock.updateStorageSettings({ default_limit_bytes: 5 * GIB, reason: "set cap" });
    expect(await limit()).toBe(5 * GIB);
    const row = await adminMock.setStorageLimit("c_o_sun", {
      mode: "custom",
      limit_bytes: GIB,
      reason: "lower it",
    });
    expect(row.over_limit).toBe(true);
    await adminMock.setStorageLimit("c_o_sun", { mode: "unlimited", reason: "lift it" });
    expect(await limit()).toBeNull();
  });
});
