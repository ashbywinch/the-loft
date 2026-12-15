/** Google OAuth: the authorization-code flow with PKCE and ID-token verification. */

import { base64UrlDecode, base64UrlEncode } from "./encoding";

export class OAuthError extends Error {}

export interface GoogleIdentity {
  email: string;
  subject: string;
}

export interface GoogleOAuthOptions {
  clientId: string;
  clientSecret: string;
  publicUrl: string;
  fetchImpl: typeof fetch;
  nowMs: () => number;
  authorizationUri?: string;
  tokenUri?: string;
  jwksUri?: string;
}

interface JwkKey extends JsonWebKey {
  kid?: string;
}

interface JwksDocument {
  keys?: JwkKey[];
}

const ISSUERS = new Set(["https://accounts.google.com", "accounts.google.com"]);

export class GoogleOAuth {
  static readonly AUTHORIZATION_URI = "https://accounts.google.com/o/oauth2/v2/auth";
  static readonly TOKEN_URI = "https://oauth2.googleapis.com/token";
  static readonly JWKS_URI = "https://www.googleapis.com/oauth2/v3/certs";
  static readonly SCOPES = "openid email profile";
  static readonly JWKS_DEFAULT_TTL_MS = 60 * 60 * 1000;
  static readonly CLOCK_SKEW_MS = 30 * 1000;

  private jwks: Map<string, JwkKey> = new Map();
  private jwksExpiresAtMs = 0;

  constructor(private readonly options: GoogleOAuthOptions) {}

  async pkceChallenge(verifier: string): Promise<string> {
    const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(verifier));
    return base64UrlEncode(new Uint8Array(digest));
  }

  authorizationUrl(state: string, challenge: string, nonce: string): string {
    const url = new URL(this.options.authorizationUri ?? GoogleOAuth.AUTHORIZATION_URI);
    url.searchParams.set("client_id", this.options.clientId);
    url.searchParams.set("redirect_uri", `${this.options.publicUrl}/auth/callback`);
    url.searchParams.set("response_type", "code");
    url.searchParams.set("scope", GoogleOAuth.SCOPES);
    url.searchParams.set("state", state);
    url.searchParams.set("code_challenge", challenge);
    url.searchParams.set("code_challenge_method", "S256");
    url.searchParams.set("nonce", nonce);
    url.searchParams.set("prompt", "select_account");
    url.searchParams.set("access_type", "online");
    return url.toString();
  }

  async exchangeCode(code: string, verifier: string): Promise<string> {
    const body = new URLSearchParams({
      code,
      client_id: this.options.clientId,
      client_secret: this.options.clientSecret,
      redirect_uri: `${this.options.publicUrl}/auth/callback`,
      grant_type: "authorization_code",
      code_verifier: verifier,
    });
    const response = await this.options.fetchImpl(this.options.tokenUri ?? GoogleOAuth.TOKEN_URI, {
      method: "POST",
      headers: { "Content-Type": "application/x-www-form-urlencoded" },
      body: body.toString(),
    });
    if (!response.ok) {
      throw new OAuthError(`Google token exchange failed with HTTP ${response.status}`);
    }
    let document: Record<string, unknown>;
    try {
      document = (await response.json()) as Record<string, unknown>;
    } catch {
      throw new OAuthError("Google token exchange returned invalid JSON");
    }
    if (typeof document.id_token !== "string" || !document.id_token) {
      throw new OAuthError("Google token exchange returned no id_token");
    }
    return document.id_token;
  }

  async verifyIdToken(token: string, expectedNonce: string): Promise<GoogleIdentity> {
    const parts = token.split(".");
    if (parts.length !== 3) {
      throw new OAuthError("id_token is not a three-part JWT");
    }
    const [encodedHeader, encodedPayload, encodedSignature] = parts;
    let header: Record<string, unknown>;
    let claims: Record<string, unknown>;
    try {
      header = JSON.parse(new TextDecoder().decode(base64UrlDecode(encodedHeader))) as Record<string, unknown>;
      claims = JSON.parse(new TextDecoder().decode(base64UrlDecode(encodedPayload))) as Record<string, unknown>;
    } catch {
      throw new OAuthError("id_token is not valid base64url JSON");
    }
    if (header.alg !== "RS256" || typeof header.kid !== "string" || !header.kid) {
      throw new OAuthError("id_token is not an RS256 token with a key id");
    }
    const key = await this.signingKey(header.kid);
    let validSignature: boolean;
    try {
      validSignature = await crypto.subtle.verify(
        "RSASSA-PKCS1-v1_5",
        key,
        base64UrlDecode(encodedSignature),
        new TextEncoder().encode(`${encodedHeader}.${encodedPayload}`),
      );
    } catch {
      throw new OAuthError("id_token signature did not verify");
    }
    if (!validSignature) {
      throw new OAuthError("id_token signature did not verify");
    }
    const nowMs = this.options.nowMs();
    const issuer = claims.iss;
    if (typeof issuer !== "string" || !ISSUERS.has(issuer)) {
      throw new OAuthError("id_token issuer is not Google");
    }
    const audience = claims.aud;
    const audienceOk =
      (typeof audience === "string" && audience === this.options.clientId) ||
      (Array.isArray(audience) && audience.includes(this.options.clientId));
    if (!audienceOk) {
      throw new OAuthError("id_token audience does not match the client");
    }
    const expiresAt = claims.exp;
    if (typeof expiresAt !== "number" || expiresAt * 1000 + GoogleOAuth.CLOCK_SKEW_MS <= nowMs) {
      throw new OAuthError("id_token is expired");
    }
    const issuedAt = claims.iat;
    if (typeof issuedAt === "number" && issuedAt * 1000 > nowMs + GoogleOAuth.CLOCK_SKEW_MS * 10) {
      throw new OAuthError("id_token was issued in the future");
    }
    if (claims.nonce !== expectedNonce) {
      throw new OAuthError("id_token nonce does not match the sign-in request");
    }
    if (claims.email_verified !== true && claims.email_verified !== "true") {
      throw new OAuthError("id_token email is not verified");
    }
    if (
      typeof claims.email !== "string" ||
      !claims.email.trim() ||
      typeof claims.sub !== "string" ||
      !claims.sub.trim()
    ) {
      throw new OAuthError("id_token carries no verified email or subject");
    }
    return { email: claims.email.trim().toLowerCase(), subject: claims.sub };
  }

  private async signingKey(kid: string): Promise<CryptoKey> {
    const nowMs = this.options.nowMs();
    if (this.jwks.size === 0 || nowMs >= this.jwksExpiresAtMs) {
      await this.refreshJwks();
    }
    let jwk = this.jwks.get(kid);
    if (!jwk) {
      await this.refreshJwks();
      jwk = this.jwks.get(kid);
    }
    if (!jwk) {
      throw new OAuthError(`Google signing key ${kid} was not found`);
    }
    try {
      return await crypto.subtle.importKey("jwk", jwk, { name: "RSASSA-PKCS1-v1_5", hash: "SHA-256" }, false, [
        "verify",
      ]);
    } catch {
      throw new OAuthError(`Google signing key ${kid} could not be imported`);
    }
  }

  private async refreshJwks(): Promise<void> {
    const response = await this.options.fetchImpl(this.options.jwksUri ?? GoogleOAuth.JWKS_URI);
    if (!response.ok) {
      throw new OAuthError(`Google signing keys request failed with HTTP ${response.status}`);
    }
    let document: JwksDocument;
    try {
      document = (await response.json()) as JwksDocument;
    } catch {
      throw new OAuthError("Google signing keys returned invalid JSON");
    }
    if (!Array.isArray(document.keys) || document.keys.length === 0) {
      throw new OAuthError("Google signing keys were empty");
    }
    const keys = new Map<string, JwkKey>();
    for (const key of document.keys) {
      if (typeof key.kid === "string" && key.kid) {
        keys.set(key.kid, key);
      }
    }
    if (keys.size === 0) {
      throw new OAuthError("Google signing keys carried no key ids");
    }
    const cacheControl = response.headers.get("cache-control") ?? "";
    const maxAge = /max-age=(\d+)/.exec(cacheControl);
    const ttlMs = maxAge ? Number(maxAge[1]) * 1000 : GoogleOAuth.JWKS_DEFAULT_TTL_MS;
    this.jwks = keys;
    this.jwksExpiresAtMs = this.options.nowMs() + ttlMs;
  }
}
