import { apiBaseUrl } from "./env";

describe("apiBaseUrl", () => {
  it("defaults to the local API", () => {
    expect(apiBaseUrl({})).toBe("http://127.0.0.1:8000");
    expect(apiBaseUrl({ TRADEX_API_URL: "  " })).toBe("http://127.0.0.1:8000");
  });

  it("uses TRADEX_API_URL when set", () => {
    expect(apiBaseUrl({ TRADEX_API_URL: "https://api.tradex.test" })).toBe("https://api.tradex.test");
  });

  it("rejects malformed URLs", () => {
    expect(() => apiBaseUrl({ TRADEX_API_URL: "api.tradex.test" })).toThrow(/must start with/);
  });

  it("reads process.env by default", () => {
    expect(apiBaseUrl()).toMatch(/^https?:\/\//);
  });
});
