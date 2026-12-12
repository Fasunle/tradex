import "@testing-library/jest-dom/vitest";

/**
 * jsdom would really try to open sockets: the app shell connects on render. Tests that check
 * the live connection pass their own `connect`; everything else gets this silent stand-in.
 */
class SilentWebSocket {
  static readonly instances: SilentWebSocket[] = [];
  onmessage: ((event: { data: unknown }) => void) | null = null;
  onclose: ((event: { code: number }) => void) | null = null;
  constructor(readonly url: string) {
    SilentWebSocket.instances.push(this);
  }
  close() {}
}
globalThis.WebSocket = SilentWebSocket as unknown as typeof WebSocket;
