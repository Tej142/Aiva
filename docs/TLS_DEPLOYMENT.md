# TLS & WSS Reverse Proxy Setup (Caddy + Let's Encrypt)

Android blocks cleartext HTTP/WS in release builds (`usesCleartextTraffic="false"`). Production and staging mobile/desktop traffic must terminate TLS (`https://` and `wss://`) at a reverse proxy in front of `aiva_server.py`.

## 1. Prerequisites on Oracle Cloud VM
1. Point your domain (e.g., `aivaserve.duckdns.org` or your custom domain) to the Oracle Cloud public IP (`A` record).
2. Open TCP ports `80` (ACME HTTP-01 challenge + HTTP->HTTPS redirect) and `443` (HTTPS/WSS) in:
   - **Oracle VCN Security List / NSG** (Ingress rules `0.0.0.0/0` -> TCP `80`, `443`).
   - **VM OS Firewall (`iptables` / `firewalld`)**:
     ```bash
     sudo firewall-cmd --permanent --add-service=http --add-service=https
     sudo firewall-cmd --reload
     ```
3. Bind `aiva_server.py` on loopback or private interface (`127.0.0.1:5000` or `0.0.0.0:5000` firewalled from external access).

## 2. Caddyfile (`/etc/caddy/Caddyfile`)
Caddy automatically obtains and renews Let's Encrypt TLS certificates and transparently upgrades `/ws/device` and `/ws/hud` to `wss://`:

```caddy
your-aiva-domain.com {
    encode gzip zstd

    # Allow up to 20 MB artifact uploads (screenshots / files)
    request_body {
        max_size 20MB
    }

    reverse_proxy 127.0.0.1:5000 {
        header_up Host {host}
        header_up X-Real-IP {remote_host}
        header_up X-Forwarded-For {remote_host}
        header_up X-Forwarded-Proto {scheme}
    }
}
```

Apply and verify:
```bash
sudo caddy validate --config /etc/caddy/Caddyfile
sudo systemctl enable --now caddy
sudo systemctl reload caddy
curl -fsS https://your-aiva-domain.com/health
```

## 3. Local Development on Android Emulator / Physical Device
- **Debug APK (`debug` buildType only):** `android-app/app/src/debug/res/xml/network_security_config.xml` permits `10.0.2.2` (Android Emulator -> host `127.0.0.1`) and `localhost` / LAN testing.
- **Release APK (`release` buildType):** Cleartext traffic is strictly disabled (`usesCleartextTraffic="false"`). Only `https://` and `wss://` endpoints are accepted.
