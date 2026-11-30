import { describe, expect, it } from "vitest";

import { friendlyMessage } from "./errors";

describe("friendlyMessage — detail passthrough", () => {
  it("surfaces a curated 400 detail (e.g. no active company)", () => {
    // regression: 400 details are user-safe and must reach the toast
    expect(friendlyMessage(400, "Select a company first")).toBe(
      "Select a company first"
    );
  });

  it("surfaces 404 and 409 details", () => {
    expect(friendlyMessage(404, "No such invite")).toBe("No such invite");
    expect(friendlyMessage(409, "Already a member")).toBe("Already a member");
  });

  it("keeps 422 generic (pydantic internals are not user-safe)", () => {
    expect(friendlyMessage(422, "body.email: value is not a valid email")).toBe(
      "Please check the highlighted details and try again."
    );
  });

  it("falls back to a generic 400 message when no detail is given", () => {
    expect(friendlyMessage(400)).toBe(
      "Please check the highlighted details and try again."
    );
  });

  it("never surfaces 500 server detail", () => {
    expect(friendlyMessage(500, "Traceback: KeyError")).toBe(
      "Something went wrong on our side. Please try again."
    );
  });

  it("maps network status 0 to a reachability message", () => {
    expect(friendlyMessage(0)).toMatch(/can't reach the server/i);
  });
});
