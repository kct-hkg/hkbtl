# Deploying HK ChronoBuild to Amazon S3 + CloudFront

Because HK ChronoBuild is 100% static (~95 MB total), hosting it on **Amazon S3 (private bucket) + CloudFront** eliminates EC2 compute costs (effectively **$0–$1/month** within CloudFront's Always-Free 1 TB/month egress tier), serves Hong Kong visitors from CloudFront's Hong Kong PoP (~5–10 ms), and scales to 100,000+ concurrent users automatically.

---

## One-Time AWS Console Setup

### 1. Create a Private S3 Bucket
- Region: **`ap-east-1` (Hong Kong)** or **`ap-northeast-1` (Tokyo)**.
- Name: e.g. `hk-chronobuild-static`.
- Keep **Block all public access = ON** (do **not** enable S3 Static Website Hosting).

### 2. Request a Free SSL Certificate in AWS ACM (`us-east-1` ONLY)
- Switch AWS Console region to **`us-east-1` (N. Virginia)** (required by CloudFront).
- Request a public certificate for `hb1.arthropok.com` using **DNS validation**.
- Add the ACM validation `CNAME` record in Cloudflare DNS as **DNS-only (Grey Cloud)**. Wait ~1–2 min for status **Issued**.

### 3. Create the CloudFront Distribution
- **Origin domain:** Select your private S3 bucket.
- **Origin access:** Select **Origin access control settings (recommended)** → create a new OAC.
- **Viewer protocol policy:** `Redirect HTTP to HTTPS`.
- **Cache policy:** `CachingOptimized` (respects S3 `Cache-Control` headers and caches HTTP `206` byte-Range requests for `buildings-3d.pmtiles`).
- **Price class:** **`Use all edge locations`** (required to include Hong Kong edge PoPs).
- **Alternate domain name (CNAME):** `hb1.arthropok.com` → attach your `us-east-1` ACM certificate.
- **Default root object:** `index.html`.
- After creating the distribution, click **Copy policy** from the banner and paste it into your S3 bucket's **Permissions → Bucket policy**.

### 4. (Optional) Keep Basic Auth While Testing
1. In **CloudFront → Functions**, create a function (`hk-chronobuild-viewer-request`, runtime **`cloudfront-js-2.0`**).
2. Paste [cloudfront-basic-auth.js](./cloudfront-basic-auth.js) and replace `REPLACE_WITH_BASE64_OF_USERNAME_COLON_PASSWORD` with the output of:
   ```bash
   printf 'herbert:YOUR_PASSWORD' | base64
   ```
3. Publish the function and associate it with your distribution's **Viewer request** event.
4. When ready to launch publicly, set `AUTH_ENABLED = false` and republish (preserving clean SPA routing).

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

```bash
export S3_BUCKET="hk-chronobuild-static"
export CLOUDFRONT_DISTRIBUTION_ID="E1234567890ABC"

# Preview what will upload (no AWS changes)
./deploy/deploy-s3-cloudfront.sh --dry-run

# Build and deploy live
./deploy/deploy-s3-cloudfront.sh
```

### Cutover DNS in Cloudflare
1. Verify the site loads cleanly on your `https://dxxxx.cloudfront.net` domain (including 3D buildings, timeline, and search).
2. In Cloudflare DNS, replace the `hb1.arthropok.com` `A` record (`54.250.150.203`) with a **`CNAME` → `dxxxx.cloudfront.net`** set to **DNS-only (Grey Cloud)**.
3. Once verified on `https://hb1.arthropok.com`, you can stop the `hk-chronobuild` Docker container on EC2.
