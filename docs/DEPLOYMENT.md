# Deployment

The bot uses Telegram **long polling**: it only makes outbound HTTPS calls (Telegram, Google Sheets, optionally Gemini).
Nothing connects *to* it, so you open no inbound ports and need no domain or certificate.

Resources: about 250 MB of RAM and a small fraction of one CPU core. A Raspberry Pi, an old PC or the cheapest VPS is
plenty. The guide below uses a Hetzner Cloud server in Germany, but any Linux box works.

| Option | Best for |
|---|---|
| [systemd on a VPS](#option-a-systemd-recommended) | simplest, easiest to debug |
| [Docker Compose](#option-b-docker-compose) | you already run Docker, or want one-command updates |

## Create the server (Hetzner example)

1. In the Hetzner Cloud console create a project and a server: the smallest shared-vCPU plan, **Ubuntu 24.04**, any
   location. Add your SSH public key (do not use password login).
2. Add a firewall that allows **inbound TCP 22 only** (nothing else is needed) and attach it to the server.
3. SSH in as root, then:

```bash
apt update && apt -y upgrade
apt -y install python3-venv git
adduser --system --group --home /var/lib/didbaan-bot didbaan
timedatectl set-timezone UTC            # the bot has its own TIMEZONE setting; keep the OS simple
```

Optional hardening: `apt -y install unattended-upgrades fail2ban`, and disable SSH password login in
`/etc/ssh/sshd_config` (`PasswordAuthentication no`).

## Option A: systemd (recommended)

```bash
git clone https://github.com/eulercodes/DidbaanBot.git /opt/didbaan-bot
python3 -m venv /opt/didbaan-bot/venv
/opt/didbaan-bot/venv/bin/pip install -r /opt/didbaan-bot/requirements.txt

mkdir -p /etc/didbaan-bot
cp /opt/didbaan-bot/.env.example /etc/didbaan-bot/didbaan.env
nano /etc/didbaan-bot/didbaan.env                   # token, SHEET_ID, ALLOWED_USER_IDS, ...
# upload your key from your computer:  scp key.json root@SERVER:/etc/didbaan-bot/service_account.json
chown -R root:didbaan /etc/didbaan-bot && chmod 750 /etc/didbaan-bot && chmod 640 /etc/didbaan-bot/*
```

In `/etc/didbaan-bot/didbaan.env` use absolute paths:

```ini
GOOGLE_CREDENTIALS_FILE=/etc/didbaan-bot/service_account.json
DATA_DIR=/var/lib/didbaan-bot
```

Install and start the service (the unit is in [`deploy/didbaan-bot.service`](../deploy/didbaan-bot.service)):

```bash
cp /opt/didbaan-bot/deploy/didbaan-bot.service /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now didbaan-bot
journalctl -u didbaan-bot -f          # live log; Ctrl+C to leave
```

The unit runs as the unprivileged `didbaan` user, can only write to `/var/lib/didbaan-bot`, and has a memory ceiling.
A CPU ceiling is included but commented out: uncomment `CPUQuota=25%` if your host gives you a quarter of a core and you
want the bot to stay polite to its neighbours.

### Updating

```bash
cd /opt/didbaan-bot && git pull
./venv/bin/pip install -r requirements.txt
systemctl restart didbaan-bot
```

Read [CHANGELOG.md](../CHANGELOG.md) first: a release may add a setting or ask you to run `/check`.

## Option B: Docker Compose

```bash
git clone https://github.com/eulercodes/DidbaanBot.git && cd DidbaanBot
cp .env.example .env && nano .env
cp /path/to/key.json service_account.json
mkdir -p data && sudo chown 10001:10001 data      # the container runs as an unprivileged user (uid 10001)
docker compose up -d --build
docker compose logs -f
```

`docker-compose.yml` mounts `./data` (state) and the key file read-only, restarts the bot automatically and caps memory.
To use a published image instead of building, see the `image:` line in the compose file and the GitHub release notes.
Update with `git pull && docker compose up -d --build`.

## Backups

* **Your data lives in the Google Sheet.** Use *File → Version history* and, if you like, a monthly
  *File → Download → .xlsx*.
* The bot's own state is the small file `DATA_DIR/state.json` (per-person settings, opening balance, AI call counters).
  Losing it is harmless except for `/balance`, which you can set again. Copy it with a cron job if you care:
  `0 3 * * 0 cp /var/lib/didbaan-bot/state.json /root/state-$(date +\%F).json`.

## Monitoring

* `systemctl status didbaan-bot` and `journalctl -u didbaan-bot --since today`.
* The bot restarts itself after a crash (`Restart=always`). A busy log line such as `404 Not Found` from
  `generativelanguage.googleapis.com` means a Gemini model was retired; see
  [TROUBLESHOOTING.md](TROUBLESHOOTING.md#gemini).
* **Never paste raw logs publicly without checking them.** Older versions printed the bot token in request URLs;
  v3 mutes that, but check anyway.

## Running more than one copy

Telegram allows only one process to poll a token at a time. If you see `Conflict: terminated by other getUpdates
request`, another copy (an old test, a second server) is still running. Stop it.
