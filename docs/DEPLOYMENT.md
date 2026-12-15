# Deployment

The bot talks to the chat apps by **long polling**: it only makes outbound HTTPS calls (Telegram, Bale, optionally Gemini) and
connects to its database. Nothing connects *to* it, so you open no inbound ports and need no domain or certificate.

Resources: about 250 MB of RAM and a small fraction of one CPU core for a household; a few hundred people fit on the same box
with PostgreSQL. A Raspberry Pi, an old PC or the cheapest VPS is plenty. The guide below uses a Hetzner Cloud server in
Germany, but any Linux box works.

| Option | Best for |
|---|---|
| [systemd on a VPS](#option-a-systemd-recommended) | simplest, easiest to debug |
| [Docker Compose](#option-b-docker-compose) | you already run Docker, or want one-command updates |

## Choose the database

| | SQLite (default) | PostgreSQL |
|---|---|---|
| Setup | none, one file | a database and a user |
| Good for | a household, a few friends | open sign-up, many people, a business |
| Backups | copy the file (use `sqlite3 .backup`) | `pg_dump` |

Switch by setting `DATABASE_URL`. The schema is created and upgraded automatically when the bot starts
(`python -m didbaan db status` shows where it stands).

PostgreSQL on the same server:

```bash
apt -y install postgresql
sudo -u postgres psql -c "CREATE USER didbaan WITH PASSWORD 'a-long-random-password';"
sudo -u postgres psql -c "CREATE DATABASE didbaan OWNER didbaan;"
# in the env file:   DATABASE_URL=postgresql://didbaan:a-long-random-password@localhost:5432/didbaan
```

## Create the server (Hetzner example)

1. In the Hetzner Cloud console create a project and a server: the smallest shared-vCPU plan, **Ubuntu 24.04**, any
   location. Add your SSH public key (do not use password login).
2. Add a firewall that allows **inbound TCP 22 only** (nothing else is needed) and attach it to the server.
3. SSH in as root, then:

```bash
apt update && apt -y upgrade
apt -y install python3-venv git
adduser --system --group --home /var/lib/didbaan-bot didbaan
timedatectl set-timezone UTC            # budgets have their own time zone; keep the OS simple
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
nano /etc/didbaan-bot/didbaan.env                   # tokens, DATABASE_URL, SIGNUP_MODE, ...
chown -R root:didbaan /etc/didbaan-bot && chmod 750 /etc/didbaan-bot && chmod 640 /etc/didbaan-bot/*
```

The unit sets `DATA_DIR=/var/lib/didbaan-bot` (the SQLite file lives there when `DATABASE_URL` is empty). Install and start
(the unit is in [`deploy/didbaan-bot.service`](../deploy/didbaan-bot.service)):

```bash
cp /opt/didbaan-bot/deploy/didbaan-bot.service /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now didbaan-bot
journalctl -u didbaan-bot -f          # live log; Ctrl+C to leave
```

Check the configuration any time with
`sudo -u didbaan env $(cat /etc/didbaan-bot/didbaan.env | xargs) /opt/didbaan-bot/venv/bin/python -m didbaan doctor`.

The unit runs as the unprivileged `didbaan` user, can only write to `/var/lib/didbaan-bot`, and has a memory ceiling. A CPU
ceiling is included but commented out: uncomment `CPUQuota=25%` if your host gives you a quarter of a core.

### Updating

```bash
cd /opt/didbaan-bot && git pull
./venv/bin/pip install -r requirements.txt
systemctl restart didbaan-bot          # new database migrations run by themselves at start
```

Read [CHANGELOG.md](../CHANGELOG.md) first. **Back up the database before an update that contains a migration.**

## Option B: Docker Compose

```bash
git clone https://github.com/eulercodes/DidbaanBot.git && cd DidbaanBot
cp .env.example .env && nano .env
mkdir -p data && sudo chown 10001:10001 data      # the container runs as an unprivileged user (uid 10001)
docker compose up -d --build                       # SQLite
docker compose logs -f
```

With PostgreSQL in a second container: set `DATABASE_URL=postgresql://didbaan:CHANGE_ME@db:5432/didbaan` in `.env`, change the
password in `docker-compose.yml` to match, and run `docker compose --profile postgres up -d --build`. Update with
`git pull && docker compose up -d --build`. To use a published image instead of building, see the `image:` line.

## Backups (everybody's budgets are in the database: protect it)

* **SQLite**: `sqlite3 /var/lib/didbaan-bot/didbaan.db ".backup '/root/didbaan-$(date +%F).db'"` from cron
  (a plain `cp` while the bot runs can copy a half-written file).
* **PostgreSQL**: `pg_dump -Fc didbaan > /root/didbaan-$(date +%F).dump` from cron; restore with `pg_restore`.
* Keep backups off the server, encrypted, and delete old ones: they hold private financial data.
* Every person can also `/export` their own budget at any time.

## Monitoring and signing up

* **Health check**: `python -m didbaan health` exits `0` when the database answers and the scheduler ticked in the last 3 minutes
  (`--max-age` changes that). The Docker image and the compose file already use it, so `docker ps` shows `healthy` / `unhealthy`.
  For systemd, run it from any monitor (cron, Uptime Kuma's command check, ...).
* **Failure alerts**: when a job (reminders, recurring entries, reviews, ...) or the scheduler fails, every id in `ADMIN_USER_IDS` gets a
  Telegram message, at most once an hour per place. It names the kind of error only, never budget data; the details are in the log.
  `/admin` shows the last tick and the failure count.

* `systemctl status didbaan-bot` and `journalctl -u didbaan-bot --since today`.
* `/admin` (for ids in `ADMIN_USER_IDS`) shows counts of people, budgets and entries, never budget contents.
* The bot restarts itself after a crash (`Restart=always`). A log line such as `404 Not Found` from
  `generativelanguage.googleapis.com` means a Gemini model was retired; see [TROUBLESHOOTING.md](TROUBLESHOOTING.md#gemini).
* If the bot is for a few people, set `SIGNUP_MODE=invite` or `closed`. With `open`, anybody who finds it can start a budget
  (each is limited by `MAX_WORKSPACES_PER_USER` and `RATE_LIMIT_PER_MINUTE`).
* **Never paste raw logs publicly without checking them.**

## Running more than one copy

Telegram allows only one process to poll a token at a time. If you see `Conflict: terminated by other getUpdates request`,
another copy (an old test, a second server, the old version 3 bot) is still running. Stop it. The database itself can be
shared by several processes, but each chat token must be polled by exactly one.
