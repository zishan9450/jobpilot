export const BRIDGE_PAGE_SOURCE = "jobpilot-web";
export const BRIDGE_EXT_SOURCE = "jobpilot-extension";

export const ALLOWED_BRIDGE_ORIGINS = [
  "https://jobpilot-six-indol.vercel.app",
  "http://localhost:3000",
] as const;

export type BridgeMessageType = "PING" | "CONNECT" | "DISCONNECT";

export type BridgeReply = {
  source: typeof BRIDGE_EXT_SOURCE;
  requestId: string;
  type: BridgeMessageType;
  ok: boolean;
  installed: boolean;
  connected: boolean;
  error: string;
};

export function isAllowedBridgeOrigin(origin: string): boolean {
  return (ALLOWED_BRIDGE_ORIGINS as readonly string[]).includes(origin);
}

export function chromeWebStoreUrl(): string {
  return process.env.NEXT_PUBLIC_CHROME_WEB_STORE_URL?.trim() || "";
}
