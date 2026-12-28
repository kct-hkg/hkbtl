# Deploying Hong Kong Building Timeline to Amazon S3 + CloudFront

Because **Hong Kong Building Timeline (香港樓宇時光機)** is 100% static (~95 MB total), hosting it on **Amazon S3 (private bucket) + CloudFront** eliminates EC2 compute costs (effectively **$0–$1/month** within CloudFront's Always-Free 1 TB/month egress tier), serves Hong Kong visitors from CloudFront's Hong Kong PoP (~5–10 ms), and scales to 100,000+ concurrent users automatically.

---

## One-Time AWS Console Setup

### 1. Create a Private S3 Bucket
- Region: **`ap-east-1` (Hong Kong)** (opt-in under *Account → AWS Regions*) or **`ap-northeast-1` (Tokyo)**.
- Name: e.g. `hkbtl-static`.
- Keep **Block all public access = ON** (do **not** enable S3 Static Website Hosting).

### 2. Request a Free SSL Certificate in AWS ACM (`us-east-1` ONLY)
- Switch AWS Console region to **`us-east-1` (N. Virginia)** (required by CloudFront).
- Request a public certificate for **`hkbtl.kcth.dev`** using **DNS validation** *(optional: request `*.kcth.dev` + `kcth.dev` if you plan to host other subdomains on AWS later)*.
- Add the ACM validation `CNAME` record in Cloudflare DNS (`kcth.dev` zone) as **DNS-only (Grey Cloud)**. Leave this record permanently so ACM auto-renews. Wait ~1–2 min for status **Issued**.

### 3. Create the CloudFront Distribution
- **Origin domain:** Select your private S3 bucket (`hkbtl-static`).
- **Origin access:** Select **Origin access control settings (recommended)** → create a new OAC.
- **Viewer protocol policy:** `Redirect HTTP to HTTPS`.
- **Allowed HTTP methods:** `GET, HEAD`.
- **Cache policy:** `CachingOptimized` (respects S3 `Cache-Control` headers and caches HTTP `206` byte-Range requests for `buildings-3d.pmtiles`).
- **Response headers policy:** Select AWS managed **`SecurityHeadersPolicy`** (adds HSTS, `X-Content-Type-Options: nosniff`, `X-Frame-Options`, `Referrer-Policy`).
- **Price class:** **`Use all edge locations`** (required to include Hong Kong edge PoPs).
- **Alternate domain name (CNAME):** **`hkbtl.kcth.dev`** → attach your `us-east-1` ACM certificate.
- **Default root object:** `index.html`.
- After creating the distribution, click **Copy policy** from the banner and paste it into your S3 bucket's **Permissions → Bucket policy**.

### 4. Attach CloudFront Function (SPA Routing & Public Mode)
1. In **CloudFront → Functions**, create a function (`hkbtl-viewer-request`, runtime **`cloudfront-js-2.0`**).
2. Paste [cloudfront-basic-auth.js](./cloudfront-basic-auth.js):
   - **For public launch:** Set **`const AUTH_ENABLED = false;`** (preserves clean SPA routing to `/index.html` without masking real `404`s under `/assets/` or `/data/`).
   - *(Optional private testing first)*: Keep `AUTH_ENABLED = true` and replace `REPLACE_WITH_BASE64_OF_USERNAME_COLON_PASSWORD` with the output of `printf 'herbert:YOUR_PASSWORD' | base64`, then flip `AUTH_ENABLED = false` and republish right before public DNS cutover.
3. Publish the function and associate it with your distribution's **Viewer request** event.

### 5. Create a Minimal IAM Deploy Policy
Attach this inline policy to your deploy IAM user (replacing `<BUCKET_NAME>`, `<ACCOUNT_ID>`, and `<DISTRIBUTION_ID>`):

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Effect": "Allow",
      "Action": ["s3:ListBucket"],
      "Resource": "arn:aws:s3:::<BUCKET_NAME>"
    },
    {
      "Effect": "Allow",
      "Action": ["s3:PutObject", "s3:DeleteObject"],
      "Resource": "arn:aws:s3:::<BUCKET_NAME>/*"
    },
    {
      "Effect": "Allow",
      "Action": ["cloudfront:CreateInvalidation"],
      "Resource": "arn:aws:cloudfront::<ACCOUNT_ID>:distribution/<DISTRIBUTION_ID>"
    }
  ]
}
```

---

## Deploying & Updating

> **Important:** Large generated data bundles under `web/public/data/` (`buildings-3d.pmtiles`, `buildings-points.geojson`, `search-index.json`, and the 256 `details/` shards) are gitignored and not stored in GitHub. Before your first deploy from a fresh clone, either copy `web/public/data/` from the existing EC2 (`ubuntu@54.250.150.203:/home/ubuntu/hk-chronobuild/web/public/data/`) or regenerate it via `python -m pipeline.run --stage all` (requires Python 3.12 + `tippecanoe`).

```bash
export S3_BUCKET="hkbtl-static"
export CLOUDFRONT_DISTRIBUTION_ID="E1234567890ABC"

# Preview what will upload (no AWS changes)
./deploy/deploy-s3-cloudfront.sh --dry-run

# Build and deploy live
./deploy/deploy-s3-cloudfront.sh
```

### Cutover DNS in Cloudflare (`kcth.dev` zone)
1. Verify the site loads cleanly on your `https://dxxxx.cloudfront.net` domain (3D buildings, timeline scrubbing, lazy search, on-demand detail shards, and `og-image.png`).
2. Confirm `AUTH_ENABLED = false` is published in `hkbtl-viewer-request` for public access.
3. In Cloudflare DNS (`kcth.dev` zone), add a **`CNAME`** record:
   - **Name:** `hkbtl`
   - **Target:** `dxxxx.cloudfront.net`
   - **Proxy status:** **DNS-only (Grey Cloud)** *(do not double-proxy Cloudflare on top of CloudFront)*
4. Verify `https://hkbtl.kcth.dev` loads publicly over HTTPS with your AWS ACM certificate and no password prompt.
5. Once confirmed, you can stop the old `hk-chronobuild` Docker container on EC2 (`docker --context default compose down` inside `/home/ubuntu/hk-chronobuild`).

---

## Automated Daily Updates (GitHub Actions)

The repository includes [`.github/workflows/data-update.yml`](../.github/workflows/data-update.yml), which checks all six HKSAR open data sources daily at **04:00 HKT (`0 20 * * *` UTC)** using pure-stdlib [`pipeline/check_updates.py`](../pipeline/check_updates.py) against [`data/reports/source-fingerprints.json`](../data/reports/source-fingerprints.json):

- **Nothing changed (~15s/day):** Exits immediately with zero rebuilds, zero S3 uploads, and zero CloudFront invalidations.
- **Only market data changed (~45s):** Fetches and validates `market-stats.json`, uploads only `/data/market-stats.json` (gzip) to S3, invalidates `/data/market-stats.json`, and commits updated `market-stats.json` + `source-fingerprints.json` (`[skip ci]`).
- **BD / RVD Names / LandsD 3D changed (~15–20 min):** Installs `tippecanoe`, Python, and Node dependencies, runs `python -m pipeline.run --stage all --force`, runs `pytest` and `vitest`, deploys via `./deploy/deploy-s3-cloudfront.sh --invalidate-all`, and commits updated manifests + `source-fingerprints.json` (`[skip ci]`).
- **Manual trigger:** Go to **Actions → Scheduled Data Update → Run workflow** to run `auto`, `market-only`, or `full` (with optional `force: true`).

### One-Time GitHub Setup
In **GitHub → `kct-hkg/hkbtl` → Settings → Secrets and variables → Actions**:
1. **Repository secrets** (required):
   - `AWS_ACCESS_KEY_ID` (from your `hkbtl-deploy` IAM user)
   - `AWS_SECRET_ACCESS_KEY` (from your `hkbtl-deploy` IAM user)
2. **Repository variables** (optional — defaults already match production):
   - `AWS_DEFAULT_REGION` (default `ap-east-1`)
   - `S3_BUCKET` (default `hkbtl-kcth-dev`)
   - `CLOUDFRONT_DISTRIBUTION_ID` (default `E3BFG7O273ATM0`)


