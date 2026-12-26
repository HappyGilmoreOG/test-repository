# Reaching Plant Monitor from other computers

Plant Monitor is a website that runs on the plant PC. Anyone who can reach that PC over the
network opens it in a web browser (Chrome, Edge, Firefox, or a tablet or phone browser). Nothing
needs to be installed on their device. People sign in with the user name and password an admin
gave them.

## 1. On the plant network (most common)

The PC running Plant Monitor shows its web addresses in two places:

- the **control panel** window, under "Open in a web browser"
- **Admin › System status**, under "Web addresses"

Other PCs on the same network use the address with the PC's name or IP, for example:

```
http://PLANT01-MON:8080
http://10.1.5.20:8080
```

If it doesn't load from another PC:

1. **Windows Firewall** on the plant PC must allow the port (8080 by default). The Windows installer
   script adds this rule. To add it by hand, run this in an administrator PowerShell:
   ```powershell
   New-NetFirewallRule -DisplayName "Plant Monitor" -Direction Inbound -Protocol TCP -LocalPort 8080 -Action Allow
   ```
2. The two PCs must be on networks that can reach each other. Ask IT whether the office network
   can reach the plant-floor network on that port.
3. Give the plant PC a **fixed IP address** (or a DNS name from IT), so the address doesn't change
   after a restart.

**As an app:** people can install the dashboards as an app with its own icon. On a PC, use Edge or
Chrome's "Install" button in the address bar. On a phone, use "Add to Home Screen". See "Installing
the dashboards as an app" in the README. The full install needs an `https://` address (section 4).

**Wall displays and TVs:** open the floor view (`http://<address>:8080/`) in full-screen browser mode
(F11), signed in as a view-only user. It refreshes itself every few seconds.

## 2. From outside the plant (home, another site, on the road)

Use the company **VPN**. Once connected, the plant address works exactly as it does on site. This is
the safest option and needs no change to Plant Monitor.

**Do not** forward a port from the internet to the plant PC. The PC sits next to your PLCs, and
exposing it directly to the internet is a real security risk.

If people need it without a VPN, ask IT to publish it through the company's existing secure access
service, with HTTPS and company sign-in in front. Examples are Microsoft Entra application proxy,
Cloudflare Access and Zscaler Private Access.

## 3. All plants in one place: the corporate overview

Rather than visiting each plant separately, run the **corporate server** at head office (see the
README). Each plant sends its data there every minute. Managers then open one address, for example
`https://plant-overview.yourcompany.com`, and see every plant. From there they can click through to
a plant's own dashboard when they're on the VPN.

The plant PCs only connect **out** to the corporate server. Nothing from outside connects in to a
plant.

## 4. HTTPS (padlock in the browser)

On a closed plant network, plain `http://` is common. Anywhere else, and always for the corporate
server, use HTTPS:

1. IT puts a reverse proxy in front of Plant Monitor that holds the certificate. IIS with URL
   Rewrite, nginx, Caddy or a load balancer all work. It forwards to `http://localhost:8080`.
2. Start Plant Monitor with the environment variable `PLANTMON_SECURE_COOKIES=1`. Sign-in cookies
   are then only sent over HTTPS.

## 5. Keeping it running

The **control panel** runs Plant Monitor only while its window is open and someone is logged in to
the PC. For a PC that should serve the website all the time, even after a reboot with nobody logged
in, install it as a **Windows service** with `deploy/windows/install-plant.ps1`. Use either the
control panel or the service, not both at once: they would both try to use the same port.
