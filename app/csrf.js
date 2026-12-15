/**
 * The CSRF token the server sets in the readable `csrf` cookie beside the
 * session cookie. State-changing fetches echo it in `X-CSRF-Token`; reads
 * are untouched.
 */

export const CSRF_COOKIE = "csrf";
export const CSRF_HEADER = "X-CSRF-Token";

export function csrfToken(cookie = document.cookie || "") {
  for (const part of String(cookie).split(";")) {
    const [name, ...rest] = part.trim().split("=");
    if (name === CSRF_COOKIE) return decodeURIComponent(rest.join("="));
  }
  return "";
}

/** Add the CSRF header to a write's fetch init, leaving reads unchanged. */
export function withCsrf(init = {}, cookie = document.cookie || "") {
  const method = String(init.method || "GET").toUpperCase();
  if (["GET", "HEAD", "OPTIONS"].includes(method)) return init;
  const token = csrfToken(cookie);
  if (!token) return init;
  const headers = new Headers(init.headers || {});
  headers.set(CSRF_HEADER, token);
  return { ...init, headers };
}

export function csrfFetch(url, init = {}) {
  return fetch(url, withCsrf(init));
}
