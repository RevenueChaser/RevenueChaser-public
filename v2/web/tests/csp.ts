/** The door's `content_security_policy()` (`v2/door/app.py`) with no Grafana origin, for every browser test that serves a
 * page under it. `v2/tests/test_door_app.py` compares the two. */
export const CSP = [
  "default-src 'self'",
  "script-src 'self'",
  "style-src 'self'",
  "img-src 'self' data:",
  "font-src 'self'",
  "connect-src 'self'",
  "frame-src 'none'",
  "frame-ancestors 'none'",
  "base-uri 'none'",
  "form-action 'none'",
].join('; ');
