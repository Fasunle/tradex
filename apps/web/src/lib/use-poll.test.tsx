import { act, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { usePoll } from "./use-poll";

function Probe({ load, ms = 1000, k = "a" }: { load: () => Promise<number | null>; ms?: number; k?: string }) {
  const { data, failed } = usePoll(load, ms, k);
  return <p>{`${data ?? "none"}:${failed ? "failed" : "ok"}`}</p>;
}

let hidden = false;
beforeEach(() => {
  vi.useFakeTimers();
  hidden = false;
  Object.defineProperty(document, "hidden", { configurable: true, get: () => hidden });
});
afterEach(() => vi.useRealTimers());

const flush = () => act(async () => {});

describe("usePoll", () => {
  it("loads now and on every interval, keeping the last data on failure", async () => {
    const results = [1, 2, null];
    const load = vi.fn(async () => (results.length > 0 ? results.shift()! : 3));
    render(<Probe load={load} />);
    await flush();
    expect(screen.getByText("1:ok")).toBeInTheDocument();
    await act(async () => vi.advanceTimersByTime(1000));
    expect(screen.getByText("2:ok")).toBeInTheDocument();
    await act(async () => vi.advanceTimersByTime(1000));
    expect(screen.getByText("2:failed")).toBeInTheDocument();
    await act(async () => vi.advanceTimersByTime(1000));
    expect(screen.getByText("3:ok")).toBeInTheDocument();
  });

  it("treats a thrown error as a failure", async () => {
    render(<Probe load={async () => Promise.reject(new Error("x"))} />);
    await flush();
    expect(screen.getByText("none:failed")).toBeInTheDocument();
  });

  it("pauses in a background tab and resumes at once when visible", async () => {
    const load = vi.fn(async () => 1);
    render(<Probe load={load} />);
    await flush();
    expect(load).toHaveBeenCalledTimes(1);
    hidden = true;
    await act(async () => vi.advanceTimersByTime(5000));
    expect(load).toHaveBeenCalledTimes(1); // the tick saw a hidden tab and stopped
    hidden = false;
    await act(async () => document.dispatchEvent(new Event("visibilitychange")));
    expect(load).toHaveBeenCalledTimes(2);
    hidden = true;
    await act(async () => document.dispatchEvent(new Event("visibilitychange")));
    expect(load).toHaveBeenCalledTimes(2); // hidden: nothing to do
  });

  it("starts over when the key changes and stops when unmounted", async () => {
    const load = vi.fn(async () => 7);
    const { rerender, unmount } = render(<Probe load={load} k="a" />);
    await flush();
    rerender(<Probe load={load} k="b" />);
    await flush();
    expect(load).toHaveBeenCalledTimes(2);
    unmount();
    await act(async () => vi.advanceTimersByTime(5000));
    expect(load).toHaveBeenCalledTimes(2);
  });

  it("ignores a result that arrives after unmount", async () => {
    let resolve: (v: number) => void = () => {};
    const load = () => new Promise<number>((r) => (resolve = r));
    const { unmount } = render(<Probe load={load} />);
    unmount();
    await act(async () => resolve(1));
    expect(screen.queryByText("1:ok")).toBeNull();
  });
});
