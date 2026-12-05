# Self-Hosted SearXNG on Oracle Cloud for AIVA Discovery Mode

SearXNG runs strictly on `127.0.0.1:8888` on the Oracle Cloud VM so only the local AIVA Python backend can query it.

## 1. Prerequisites on Oracle Cloud VM
Install Docker and the Docker Compose plugin if not already present:

```bash
sudo apt-get update && sudo apt-get install -y docker.io docker-compose-v2
sudo usermod -aG docker $USER
# Log out and back in if this was a fresh Docker install
```

Or on Oracle Linux 8/9:
```bash
sudo dnf install -y dnf-utils
sudo dnf config-manager --add-repo https://download.docker.com/linux/centos/docker-ce.repo
sudo dnf install -y docker-ce docker-ce-cli containerd.io docker-compose-plugin
sudo systemctl enable --now docker
sudo usermod -aG docker opc
```

## 2. Configure `.env` on the Oracle VM
Generate a 64-character hex secret and add SearXNG settings to `/home/opc/aiva/.env`:

```bash
openssl rand -hex 32
```

Add these lines to `/home/opc/aiva/.env`:

```dotenv
SEARXNG_URL=http://127.0.0.1:8888
SEARXNG_SECRET=<paste_generated_64_char_hex_secret_here>
```

## 3. Start SearXNG
From the repository root on the Oracle server:

```bash
cd /home/opc/aiva/deploy/searxng
docker compose --env-file /home/opc/aiva/.env up -d
```

## 4. Verify Loopback Binding & JSON Output
Verify SearXNG responds on `127.0.0.1:8888` with JSON output and is NOT listening on `0.0.0.0`:

```bash
ss -tlnp | grep 8888
curl -sS "http://127.0.0.1:8888/search?q=voice+assistant+design&format=json" | head -c 500
```

Expected: `ss` shows `127.0.0.1:8888` ONLY, and `curl` returns a JSON payload containing `"results": [...]`.

## 5. Stop or Update SearXNG
```bash
cd /home/opc/aiva/deploy/searxng
docker compose --env-file /home/opc/aiva/.env down
docker compose pull && docker compose --env-file /home/opc/aiva/.env up -d
```
