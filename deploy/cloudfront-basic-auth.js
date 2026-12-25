// CloudFront Function (Runtime: cloudfront-js-2.0) — Event type: Viewer Request
//
// Provides:
//   1. Optional HTTP Basic Auth preview gate (toggle AUTH_ENABLED = false for public launch)
//   2. Clean SPA fallback routing to /index.html without swallowing real 404s under /assets/ or /data/
//
// Generate EXPECTED_AUTH locally (do NOT commit your real password to git):
//   printf 'herbert:YOUR_PASSWORD' | base64
// Then paste the output into EXPECTED_AUTH below inside the AWS CloudFront Console.

const AUTH_ENABLED = true;
const EXPECTED_AUTH = 'Basic REPLACE_WITH_BASE64_OF_USERNAME_COLON_PASSWORD';

function handler(event) {
  const request = event.request;

  // 1. Optional Basic Auth gate while previewing
  if (AUTH_ENABLED) {
    const authHeader = request.headers.authorization;
    if (!authHeader || authHeader.value !== EXPECTED_AUTH) {
      return {
        statusCode: 401,
        statusDescription: 'Unauthorized',
        headers: {
          'www-authenticate': { value: 'Basic realm="HK ChronoBuild Preview"' },
          'cache-control': { value: 'no-store' },
          'content-type': { value: 'text/plain; charset=utf-8' },
        },
        body: 'Authentication required.',
      };
    }
  }

  // 2. SPA fallback routing (leave /assets/*, /data/*, and files with extensions untouched)
  const uri = request.uri;
  if (
    !uri.startsWith('/assets/') &&
    !uri.startsWith('/data/') &&
    !uri.includes('.')
  ) {
    request.uri = '/index.html';
  }

  return request;
}
