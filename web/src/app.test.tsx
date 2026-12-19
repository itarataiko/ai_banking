import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import { Api, ApiError, explain } from "./api";
import { pagesFor } from "./App";
import { Journal } from "./components/Journal";
import { parseLine, withCitations } from "./format";
import { compose } from "./screens/Review";

afterEach(cleanup);

describe("the request the review form writes", () => {
  it("uses the wording of the golden agent tasks", () => {
    const text = compose({
      postingId: "",
      branch: "B03",
      period: "day",
      day: "2026-07-13",
      month: "",
      family: "transfers",
      account: "",
    });
    expect(text).toBe(
      "Check the transfer postings of branch B03 (Lviv) for 13 July 2026 against the posting " +
        "rules. List each posting that breaks a rule, with the rule it breaks.",
    );
  });

  it("asks about one posting when an id is given", () => {
    const text = compose({
      postingId: "p0003067",
      branch: "B01",
      period: "month",
      day: "",
      month: "2026-08",
      family: "",
      account: "",
    });
    expect(text).toBe("Review posting P0003067.");
  });
});

describe("the API client", () => {
  it("sends the token and reports a limit with its wait", async () => {
    const seen: string[] = [];
    const fetcher = (async (_url: string, init?: RequestInit) => {
      seen.push(new Headers(init?.headers).get("Authorization") ?? "");
      return new Response(JSON.stringify({ detail: "too many requests: 10 a minute; wait a minute" }), {
        status: 429,
        headers: { "Retry-After": "60", "Content-Type": "application/json" },
      });
    }) as typeof fetch;
    const api = new Api("secret-token", "/api", fetcher);
    const error = await api.ask("What is the cash limit?", "").catch((e: unknown) => e);
    expect(seen).toEqual(["Bearer secret-token"]);
    expect(error).toBeInstanceOf(ApiError);
    expect((error as ApiError).retryAfter).toBe(60);
    expect(explain(error)).toBe("too many requests: 10 a minute; wait a minute.");
  });
});

describe("roles", () => {
  it("show each role only its own screens", () => {
    expect(pagesFor("accountant")).toEqual(["ask", "review"]);
    expect(pagesFor("chief_accountant")).toEqual(["ask", "review", "approvals"]);
    expect(pagesFor("admin")).toEqual(["admin"]);
  });
});

describe("the correction journal", () => {
  it("writes the reversal in red and strikes the wrong account", () => {
    const reversal = parseLine("debit 2600 credit 1200 -18003.71 UAH");
    const correct = parseLine("debit 2600 credit 3739 18003.71 UAH (transfer_out_business)");
    expect(reversal && correct).toBeTruthy();
    render(
      <Journal
        original={{ debit: "2600", credit: "1200", amount: "18003.71", currency: "UAH" }}
        reversal={reversal!}
        corrections={[correct!]}
      />,
    );
    expect(screen.getByText("Red reversal").className).toContain("red");
    expect(screen.getByText("1200", { selector: ".wrong" })).toBeTruthy();
    expect(screen.getByText("(wrong account)", { exact: false })).toBeTruthy();
    expect(screen.getAllByText(/18,003\.71/)).toHaveLength(3);
  });
});

describe("citations in an answer", () => {
  it("are split out so each can open its clause", () => {
    const parts = withCitations("Debit 2620 and credit 1001 [POL-005 v2, 4.1, 4.2]. Done.");
    expect(parts).toEqual([
      { text: "Debit 2620 and credit 1001 " },
      { doc: "POL-005", version: 2, sections: ["4.1", "4.2"], label: "POL-005 v2, 4.1, 4.2" },
      { text: ". Done." },
    ]);
  });
});
