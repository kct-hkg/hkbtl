# AWS EC2 Ubuntu Deployment Guide (Legacy / Self-Hosted Option)

> **Recommended:** Production is now hosted serverlessly on **Amazon S3 + CloudFront** (`https://hkbtl.kcth.dev`). See [`../deploy/AWS_S3_CLOUDFRONT.md`](../deploy/AWS_S3_CLOUDFRONT.md) for the current setup.

Hong Kong Building Timeline is a static-first web application with zero runtime database or backend server requirements. It runs effortlessly on an inexpensive AWS EC2 Ubuntu instance.

## Recommended EC2 Setup

- **AMI**: Ubuntu Server 24.04 LTS (or 22.04 LTS)
- **Instance type**: `t4g.micro` (ARM64, 1 GB RAM) or `t3.micro` (x86_64, 1 GB RAM) — sufficient for static Nginx hosting. If running the Python geospatial pipeline directly on EC2, use `t3.small` (2 GB RAM) or generate `web/public/data/` locally and upload it.
- **Storage**: 20 GB gp3 EBS
- **Security Group inbound rules**:
  - SSH (`22/tcp`) — restricted to your IP
  - HTTP (`80/tcp`) — `0.0.0.0/0`
  - HTTPS (`443/tcp`) — `0.0.0.0/0`

## Option A — Bare-Metal Ubuntu + Nginx (Recommended)

1. Clone the repository on your EC2 instance:
   ```bash
   git clone <your-repo-url> hk-chronobuild
   cd hk-chronobuild
   ```
2. Run the automated setup script (installs Nginx, Python/uv, Node.js 22 if missing, runs pipeline, builds `web/dist`, configures Nginx):
   ```bash
   sudo bash deploy/setup-ubuntu.sh
   ```
   If you already built and copied `web/public/data/` from your local machine, skip the pipeline:
   ```bash
   sudo bash deploy/setup-ubuntu.sh --skip-pipeline
   ```
3. Visit `http://<EC2_PUBLIC_IP>/`.

## Option B — Docker Compose

Ensure `web/public/data/` is generated first (via pipeline or copied from local machine), then:

```bash
docker compose up -d --build
```

Nginx serves the built app on port `80` with gzip compression, proper `application/geo+json` MIME types, `Accept-Ranges: bytes` for future `.pmtiles`, and SPA fallback.

## HTTPS with Let's Encrypt (Certbot)

Once a domain name points to your EC2 Elastic IP:

```bash
sudo apt-get update && sudo apt-get install -y certbot python3-certbot-nginx
sudo certbot --nginx -d your-domain.example.com
```

Certbot automatically configures TLS and renews certificates via systemd timer.

## Pre-Release Basic Auth & Going Public

To password-protect the Docker Compose preview without extra containers or DNS records:

1. Generate `.htpasswd` at the repo root (example using `openssl`):
   ```bash
   printf 'admin:%s\n' "$(openssl passwd -apr1 'YOUR_PASSWORD')" > .htpasswd
   chmod 644 .htpasswd
   ```
   *(If you run a non-root container or rootless Docker, ensure Nginx can read `.htpasswd`.)*
2. Enable `docker-compose.auth.yml` via `.env`:
   ```bash
   # HTTPS + Basic Auth:
   COMPOSE_FILE=docker-compose.yml:docker-compose.ssl.yml:docker-compose.auth.yml
   ```
   Then reload:
   ```bash
   docker --context default compose up -d
   ```
   Let's Encrypt renewals remain unblocked because `/.well-known/acme-challenge/` sets `auth_basic off;`.
3. **To release publicly later**: remove `:docker-compose.auth.yml` from `COMPOSE_FILE` in `.env` and run:
   ```bash
   docker --context default compose up -d
   ```

## Annual Data Refresh (Optional Cron)

Buildings Department updates `BDBIAR` yearly and Lands Department updates `Building` monthly. To refresh automatically once a month on the 1st at 03:00 HKT:

```bash
sudo crontab -e
# Add:
0 3 1 * * cd /home/ubuntu/hk-chronobuild && pipeline/.venv/bin/python -m pipeline.run --stage all --force && npm --prefix web run build && rsync -a --delete web/dist/ /var/www/hk-chronobuild/ >> /var/log/hk-chronobuild-refresh.log 2>&1
```

## Notes for Hosting

- **Static Asset Sizes**: Gzip reduces GeoJSON payloads by ~75–85%. Ensure Nginx `gzip on;` stays active (`deploy/nginx.conf`).
- **CloudFront / CDN (Optional)**: Place AWS CloudFront in front of EC2 (or host `web/dist/` on S3 + CloudFront) for zero-load global edge caching.
- **PMTiles Ready**: `deploy/nginx.conf` already sets `Accept-Ranges bytes` and MIME type for `.pmtiles` when expanding to territory-wide 3D vector tiles.
