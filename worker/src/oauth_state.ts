/** The signed, short-lived OAuth transaction cookie: state, PKCE verifier and nonce. */

import { base64UrlDecode, base64UrlEncode } from "./encoding";

export interface OAuthRequest {
  state: string;
  verifier: string;
  nonce: string;
  expires_at: number;
}

export class OAuthStateCodec {
  constructor(private readonly secret: string) {}

  private async key(): Promise<CryptoKey> {
    return crypto.subtle.importKey(
      "raw",
      new TextEncoder().encode(this.secret),
      { name: "HMAC", hash: "SHA-256" },
      false,
      ["sign", "verify"],
    );
  }

  async encode(request: OAuthRequest): Promise<string> {
    const payload = base64UrlEncode(new TextEncoder().encode(JSON.stringify(request)));
    const signature = await crypto.subtle.sign("HMAC", await this.key(), new TextEncoder().encode(payload));
    return `${payload}.${base64UrlEncode(new Uint8Array(signature))}`;
  }

  async decode(value: string, nowMs: number): Promise<OAuthRequest | null> {
    const index = value.lastIndexOf(".");
    if (index <= 0) {
      return null;
    }
    const payload = value.slice(0, index);
    const signature = value.slice(index + 1);
    let expected: Uint8Array<ArrayBuffer>;
    try {
      expected = base64UrlDecode(signature);
    } catch {
      return null;
    }
    const valid = await crypto.subtle.verify("HMAC", await this.key(), expected, new TextEncoder().encode(payload));
    if (!valid) {
      return null;
    }
    try {
      const parsed = JSON.parse(new TextDecoder().decode(base64UrlDecode(payload))) as Partial<OAuthRequest>;
      if (
        typeof parsed.state !== "string" ||
        typeof parsed.verifier !== "string" ||
        typeof parsed.nonce !== "string" ||
        typeof parsed.expires_at !== "number"
      ) {
        return null;
      }
      if (parsed.expires_at * 1000 <= nowMs) {
        return null;
      }
      return {
        state: parsed.state,
        verifier: parsed.verifier,
        nonce: parsed.nonce,
        expires_at: parsed.expires_at,
      };
    } catch {
      return null;
    }
  }
}
