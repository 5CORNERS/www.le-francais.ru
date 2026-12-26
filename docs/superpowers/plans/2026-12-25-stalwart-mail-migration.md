# Stalwart Mail Migration Implementation Plan

> **Public copy.** Addresses, accounts, IDs and private paths are replaced by placeholders in capitals, and security configuration is removed.

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Move both `.ru` support mailboxes from FirstVDS to Stalwart on Contabo, reachable through the mail proxy as `mx.le-francais.ru`, sending through Amazon SES.

**Architecture:** nginx `stream` on the mail proxy passes TCP 25/465/587/993 to Contabo FWD_SMTP/FWD_SMTPS/FWD_SUBMISSION/FWD_IMAPS with a PROXY header. Docker maps those to Stalwart's standard ports inside the container. Stalwart relays outside mail to SES. The switch is two MX records; FirstVDS keeps accepting and serving old mail for 14 days.

**Tech Stack:** Stalwart 1.2.4 (Docker Compose), vandelay 2.0.2, nginx 1.28.3 + `libnginx-mod-stream`, certbot, Amazon SES (`eu-west-1`), G-Core DNS, Python 3 standard library.

**Spec:** `docs/superpowers/specs/2026-12-25-stalwart-mail-migration-design.md`

## Global Constraints

- Hosts (ssh-mcp profiles): Contabo `files-le-francais-online` `FILES_HOST_IP`; proxy `MAIL_PROXY_PROFILE` `MAIL_PROXY_IP`; FirstVDS `files-le-francais-ru` `OLD_HOST_IP`; a test client in Russia.
- Never print passwords, hashes, private keys or AWS secrets in output, logs or chat. Secrets live in `SECRETS_DIR/` on Contabo, mode `0600`.
- All three servers carry live traffic. Copy every existing file to `<file>.bak-20261225` before editing it, and run `nginx -t` before every reload. No reboots without the owner's agreement.
- On FirstVDS, mail data and Exim/Dovecot settings are read-only until Task 8.
- Never commit without the owner's explicit instruction (`AGENTS.md`). "Checkpoint" steps report and stop; they do not commit.
- Repository scripts stay Python 3.7 compatible and contain no secrets.
- `mail.le-francais.ru` A stays `OLD_HOST_IP` until Task 8.
- Image: `stalwartlabs/stalwart@sha256:df7bab393cf4cf35c66358cec777d8329049b523ec0a3846f79741f9136b4518`.
- **The owner only:** creating the AWS access key, entering it on Contabo, reading mailbox passwords, changing mail apps, approving Task 7 and Task 8.

## Changes agreed 2026-12-25 (these override the tasks below)

- FirstVDS is shut down on 2026-12-26. There is no 14-day overlap: Task 8 follows Task 7 directly, and `mail.le-francais.ru` A moves to the proxy together with the MX records.
- Mail apps are changed at the switch. Old settings stop working then.
- The `.ru` websites, including Tinkoff notifications, move to the mail proxy before shutdown.
- `no-reply@mail.le-francais.ru` is an alias of `support@mail.le-francais.ru`, so bounces are visible. Only `forward@` is discarded.
- Test recipients: two outside addresses supplied by the owner.

## Review Focus

1. **A message arrives on FirstVDS during or after the switch** and is imported exactly once, even if its read flag changed in between. *(Task 5 unit tests, Task 7)*
2. **A password-guessing bot connects through the proxy:** its own address is banned, and the proxy never is. *(Task 6)*
3. **A mail app sits idle for 30 minutes:** new mail still appears without reconnecting. *(Task 6)*
4. **SES refuses a message** (bad recipient, bad credentials): the sender gets a failure notice in their mailbox; nothing vanishes. *(Task 6)*
5. **The certificate renews:** Stalwart serves the new one without manual work. *(Task 3)*

## Files

| File | Purpose |
|---|---|
| `bin/mail/ses_smtp_env.py` | Prompts for an AWS key, writes the SES login file |
| `bin/mail/stalwart_provision.py` | Idempotent Stalwart configuration |
| `bin/mail/maildir_delta.py` | Builds a Maildir containing only not-yet-imported messages |
| `bin/mail/mail_smoke.py` | IMAP/SMTP checks used by Tasks 4, 6 and 7 |
| `bin/mail/tests/test_*.py` | Unit tests for pure functions |
| Contabo `/opt/stalwart/` | `compose.yaml`, data, `ops/` copies of the scripts |
| Contabo firewall script + unit | Port restrictions |
| Proxy `/etc/nginx/stream.d/mail.conf` | Port forwarding |

The `bin/mail/` scripts are not kept in this repository. The deployed copies are in `/opt/stalwart/ops/` on Contabo.

---

### Task 1: SES sending credentials for Stalwart

**Files:** Create `bin/mail/ses_smtp_env.py`, `bin/mail/tests/test_ses_smtp_env.py`; Contabo `SECRETS_DIR/stalwart_ses.env`

**Interfaces:**
- Produces: env file with `SES_SMTP_USERNAME`, `SES_SMTP_PASSWORD`; `derive_smtp_password(secret_key: str, region: str) -> str`

- [ ] **Step 1: Write the failing tests**
  - `derive_smtp_password('x' * 40, 'eu-west-1')` base64-decodes to 33 bytes whose first byte is `0x04`.
  - The same key with `'eu-central-1'` gives a different result.
- [ ] **Step 2: Run them.** Expected: import error.
- [ ] **Step 3: Implement.** The derivation is AWS's fixed algorithm:

```python
def derive_smtp_password(secret_key, region):
    sig = ('AWS4' + secret_key).encode()
    for part in ('11111111', region, 'ses', 'aws4_request', 'SendRawEmail'):
        sig = hmac.new(sig, part.encode(), hashlib.sha256).digest()
    return base64.b64encode(b'\x04' + sig).decode()
```

  `main()` reads the access key ID with `input()` and the secret with `getpass`, then writes `SECRETS_DIR/stalwart_ses.env` with mode `0600`. It prints only `written`.
- [ ] **Step 4: Run the tests.** Expected: PASS.
- [ ] **Step 5: Create the IAM user** `SES_IAM_USER` through the AWS tool, without an access key, with this inline policy `send-as-le-francais-ru`:

```json
{"Version": "2012-10-17", "Statement": [{"Effect": "Allow", "Action": "ses:SendRawEmail", "Resource": "*",
  "Condition": {"StringLike": {"ses:FromAddress": ["*@le-francais.ru", "*@mail.le-francais.ru"]}}}]}
```

- [ ] **Step 6 (the owner):** In the AWS console, create an access key for `SES_IAM_USER`. Over SSH on Contabo, run `python3 /opt/stalwart/ops/ses_smtp_env.py` and enter it.
- [ ] **Step 7: Verify.** On Contabo, a Python `smtplib` STARTTLS login to `email-smtp.eu-west-1.amazonaws.com:587` with the file's values returns code 235. MAIL FROM `support@le-francais.ru` to `success@simulator.amazonses.com` is accepted. A message from `test@example.com` is refused.

### Task 2: Stalwart on a clean store, reachable only from the proxy

**Files:** Modify Contabo `/opt/stalwart/compose.yaml`; create the firewall script and unit

**Interfaces:**
- Consumes: `SECRETS_DIR/stalwart_ses.env`
- Produces: Stalwart JMAP API on `127.0.0.1:8080`; admin login in `SECRETS_DIR/stalwart_admin_{user,password}`; outside ports FWD_SMTP/FWD_SMTPS/FWD_SUBMISSION/FWD_IMAPS

- [ ] **Step 1: Set the December store aside.** Confirm no `stalwart` container is running, then `mv` `/opt/stalwart/data` and `/opt/stalwart/etc` to `*.dec2026` and create empty replacements owned by `2000:2000`. Move the December admin files in `SECRETS_DIR/` to `*.dec2026` as well.
- [ ] **Step 2: Install the firewall before publishing any port.** *(Removed from the public copy: rules.)*
- [ ] **Step 3: Update `compose.yaml`:** pinned image digest; `hostname: mx.le-francais.ru`; `env_file: SECRETS_DIR/stalwart_ses.env`; existing volumes; and these ports only:

```yaml
    ports:
      - "FILES_HOST_IP:FWD_SMTP:25"
      - "FILES_HOST_IP:FWD_SMTPS:465"
      - "FILES_HOST_IP:FWD_SUBMISSION:587"
      - "FILES_HOST_IP:FWD_IMAPS:993"
      - "127.0.0.1:8080:8080"
      - "127.0.0.1:4190:4190"
```

  Keeping port 25 inside the container means Stalwart's default rules, which key on `local_port`, still treat it as the incoming port.
- [ ] **Step 4: Start and complete first-time setup.** With an empty `etc`, Stalwart starts in bootstrap mode and logs a temporary `admin` password. Capture it to a `0600` file without displaying it. Complete the wizard at `/admin` over an SSH tunnel to `127.0.0.1:8080`: hostname `mx.le-francais.ru`, first domain `le-francais.ru`, RocksDB at `/var/lib/stalwart/`, no automatic DNS or ACME. Store the permanent admin login in `SECRETS_DIR/` and restart.
- [ ] **Step 5: Remove the December firewall rules.**
- [ ] **Step 6: Verify.**
  - `x:Domain/get` through the API returns `le-francais.ru`.
  - Contabo's FWD_SMTP and FWD_IMAPS are open from the proxy and closed from FirstVDS and the Russian test client.
  - The firewall rules survive a service restart.
  - `https://chat.le-francais.online/login/` still returns 200.
- [ ] **Step 7: Checkpoint.** Report results.

### Task 3: `mx.le-francais.ru`, proxy forwarding and certificates

**Files:** Proxy: `/etc/nginx/nginx.conf`, `/etc/nginx/stream.d/mail.conf`, `/etc/nginx/sites-available/mx.le-francais.ru.conf`. Contabo: `/etc/nginx/sites-available/mx.le-francais.ru.conf`, `/usr/local/sbin/refresh-stalwart-cert.py`, `/etc/letsencrypt/renewal-hooks/deploy/reload-services.sh`

**Interfaces:**
- Produces: public `mx.le-francais.ru` on 25/465/587/993; certificate `/etc/letsencrypt/live/mx.le-francais.ru/` on Contabo; `refresh-stalwart-cert.py` taking the certificate name as its one argument

- [ ] **Step 1: Add DNS** through the G-Core tool: `mx.le-francais.ru` A `MAIL_PROXY_IP`, TTL 300. Confirm on `ns1.gcorelabs.net` and `ns2.gcdn.services`. Touch no other record.
- [ ] **Step 2: Contabo site.** Copy the existing `mail.le-francais.ru.conf` pattern for `mx.le-francais.ru`: ACME webroot `/var/www/acme` on 80, Stalwart on 443. Start with the port 80 block only, because the certificate does not exist yet.
- [ ] **Step 3: Proxy port 80 site.** Both servers need HTTP-01 certificates for one name, so serve local challenge files first and fall back to Contabo:

```nginx
location ^~ /.well-known/acme-challenge/ {
    root /var/www/acme;
    try_files $uri @contabo_acme;
}
location @contabo_acme {
    proxy_pass http://FILES_HOST_IP:80;
    proxy_set_header Host $host;
}
```

- [ ] **Step 4: Issue both certificates** with `certbot certonly --webroot -w /var/www/acme -d mx.le-francais.ru`, first on Contabo, then on the proxy. Enable both 443 blocks; the proxy's follows its `chat.le-francais.online.conf`, with `proxy_ssl_name mx.le-francais.ru`. Add a deploy hook on the proxy that reloads nginx.

  If the proxy certificate cannot be issued, skip the proxy's 443 site and use an SSH tunnel for the web interface. Mail does not need it.
- [ ] **Step 5: Load the certificate into Stalwart.** Change `refresh-stalwart-cert.py` to take a certificate name and read `/etc/letsencrypt/live/<name>/`. It still replaces the old entry with the same name. The deploy hook calls it for `mx.le-francais.ru`, and keeps its existing nginx and `mail.le-francais.ru` handling.
- [ ] **Step 6: Install `libnginx-mod-stream`** on the proxy. Add a top-level `include /etc/nginx/stream.d/*.conf;` to `nginx.conf`, outside `http {}`. Create `mail.conf` with one `server` per pair 25→FWD_SMTP, 465→FWD_SMTPS, 587→FWD_SUBMISSION, 993→FWD_IMAPS:

```nginx
stream {
    proxy_protocol on;
    proxy_connect_timeout 10s;
    proxy_timeout 35m;
    server { listen 25; proxy_pass FILES_HOST_IP:FWD_SMTP; }
    # ...same shape for 465, 587 and 993
}
```

  Do **not** open the firewall yet: Stalwart does not trust the PROXY header until Task 4.
- [ ] **Step 7: Verify.** `nginx -t` passes on both servers. All `.online` sites still return their previous status codes through the proxy. `certbot renew --dry-run --cert-name mx.le-francais.ru` passes on both servers. (Contabo's separate `mail.le-francais.ru` certificate cannot renew while that name points to FirstVDS; it is valid until 12 March 2027 and is replaced in Task 8.) Running the deploy hook by hand leaves exactly one `mx.le-francais.ru` certificate in `x:Certificate/get`.
- [ ] **Step 8: Checkpoint.** Report results.

### Task 4: Accounts, proxy trust and SES relay

**Files:** Create `bin/mail/stalwart_provision.py`, `bin/mail/mail_smoke.py`; deploy both to Contabo `/opt/stalwart/ops/`

**Interfaces:**
- Consumes: JMAP helper `jmap(calls)` and object formats from `ADMIN_HOME/provision_stalwart.py`; `SES_SMTP_*` variables
- Produces:
  - Mailbox password files `SECRETS_DIR/mail_support_le_francais_ru_password` and `SECRETS_DIR/mail_support_mail_le_francais_ru_password`
  - `mail_smoke.py login|fetch-large|submit|inbound|no-auth-on-25|no-relay --host HOST`, reading any password from standard input, exit code 0 on success

- [ ] **Step 1: Confirm field shapes against the running server.** Read `x:SystemSettings/get`, `x:MtaStageAuth/get`, `x:MtaRoute/get`, `x:MtaOutboundStrategy/get` and `x:NetworkListener/get`. Stalwart's documentation did not state every type. Where the live schema differs from Step 2, follow the live schema and keep the stated effect.
- [ ] **Step 2: Write `stalwart_provision.py`.** It is idempotent, and a second run reports no changes. It ensures:

| Object | Value |
|---|---|
| Hostname | `mx.le-francais.ru` |
| `SystemSettings.proxyTrustedNetworks` | `MAIL_PROXY_IP` only (the global list, which is also exempt from auto-ban) |
| Listeners | keep smtp 25, submission 587, submissions 465, imaps 993, http 8080, sieve 4190; remove 110, 143 and 995 |
| Domains | `le-francais.ru`, `mail.le-francais.ru`; manual DKIM; no catch-all; relaying off |
| DKIM | selector `dkim_isp`, keys from `MAIL_TLS_DIR/dkim/` |
| `support@` on each domain | alias `PERSONAL_ALIAS` on the same domain; on `mail.le-francais.ru` also alias `no-reply`; password from its file |
| `discard@mail.le-francais.ru` | alias `forward`; random password that is not stored; active Sieve script `discard;` |
| `MtaStageAuth` | leave defaults: no login on port 25, `mustMatchSender` true |
| Route `ses` | Relay, `email-smtp.eu-west-1.amazonaws.com`, port 587, STARTTLS, certificate checked, Basic auth, secret from `EnvironmentVariable` `SES_SMTP_PASSWORD` |
| Outbound route rule | `{"match": {"0": {"if": "is_local_domain(rcpt_domain)", "then": "'local'"}}, "else": "'ses'"}` |

  Generate new mailbox passwords (`secrets.token_urlsafe(18)`) only when no `*.dec2026` copy of that file exists yet: move the December file aside, then write the new one.
- [ ] **Step 3: Run it twice, then restart Stalwart,** because listener changes need a restart. Expected: the second run reports no changes.
- [ ] **Step 4: Write `mail_smoke.py`** (standard library `imaplib` and `smtplib`, certificates always verified):
  - `no-auth-on-25`: after STARTTLS, `AUTH` is absent from the EHLO reply.
  - `no-relay`: from port 25, RCPT TO `test@example.com` gets a 5xx reply.
  - `submit`: sends with a unique subject and optional `--size`, on 465 or 587.
  - `inbound`: delivers through port 25 to `--to`, with optional `--size`.
  - `fetch-large`: downloads the message found by subject and compares its SHA-256.
- [ ] **Step 5: Open 25, 465, 587 and 993** in the proxy's firewall.
- [ ] **Step 6: Verify at once** from FirstVDS: `no-auth-on-25` and `no-relay` pass. If either fails, close the four ports again before investigating.
- [ ] **Step 7: Checkpoint.** Report results.

### Task 5: First import of existing mail

**Files:** Create `bin/mail/maildir_delta.py`, `bin/mail/tests/test_maildir_delta.py`; Contabo `MAIL_WORKDIR/` (`0700`)

**Interfaces:**
- Produces: `unique_name(filename: str) -> str`; `build_delta(source: str, dest: str, seen: set) -> set` (copies unseen messages, returns their unique names); command `maildir_delta.py SOURCE DEST SEEN_FILE [--commit]`

- [ ] **Step 1: Write the failing tests**
  - `unique_name('1766.M1P2.host,S=10:2,S') == unique_name('1766.M1P2.host,S=10:2,')`, and a name without `:2,` is returned unchanged.
  - A message seen in `new/` and later moved to `cur/` with flag `S` is not copied again.
  - A new message in `.Sent/cur` lands in `.Sent/cur` in the destination with its flags and modification time kept.
  - Folders starting `.FILTER_PREFIX` are skipped when empty; a message in one raises an error rather than being ignored.
  - `SEEN_FILE` changes only with `--commit`.
- [ ] **Step 2: Run them.** Expected: import error.
- [ ] **Step 3: Implement.** Use `shutil.copy2`. Never write to `SOURCE`. Refuse a non-empty `DEST`.
- [ ] **Step 4: Run the tests.** Expected: PASS.
- [ ] **Step 5: Copy the Maildirs** to Contabo with `rsync -a` over a temporary SSH key, restricted to read-only access.
- [ ] **Step 6: Import each mailbox:** build the delta with an empty seen list, `vandelay import maildir DELTA ARCHIVE`, then `vandelay export --url http://127.0.0.1:8080 --auth-basic <mailbox address> --account-name <mailbox address> ARCHIVE` with `VANDELAY_PASSWORD` from the mailbox password file. Use a new archive for every run. Run `--commit` only after the export succeeds.
- [ ] **Step 7: Verify over IMAP.** Counts per folder equal the source at copy time. For 5 messages per mailbox, date, read state and body SHA-256 match the source. If dates or read state are lost, stop and choose another import tool; the store holds nothing else yet, so clear the mailboxes and retry.
- [ ] **Step 8: Checkpoint.** Report results.

### Task 6: Full checks and backup, before the switch

**Files:** Contabo `/usr/local/sbin/stalwart-backup.sh`, `/etc/cron.d/stalwart-backup`

**Interfaces:**
- Consumes: `mail_smoke.py`, mailbox password files
- Produces: a pass/fail table for the owner

- [ ] **Step 1: From the Russian test client,** for both mailboxes: `login`, `submit --size 2000000` on 465 and on 587, and `fetch-large`. Repeat `fetch-large` 10 times. Expected: every run completes with a matching hash. **A stall here stops the plan:** report it.
- [ ] **Step 2: From FirstVDS:** `inbound` to all four addresses, once small and once with `--size 2000000`. Expected: delivered to the right inbox, and Stalwart's log shows `OLD_HOST_IP`, not `MAIL_PROXY_IP`.
- [ ] **Step 3: Addresses.** `typo-test@` on each domain gets a 5xx reply. `no-reply@mail.le-francais.ru` arrives in the `support@mail.le-francais.ru` inbox. `forward@mail.le-francais.ru` is accepted and appears in no mailbox. Submitting as `PERSONAL_ALIAS@` from its own mailbox works; submitting as the other domain's address is refused.
- [ ] **Step 4: Outgoing.** Send from both domains to an address the owner supplies at Gmail and one at a Russian provider. Expected in the received headers: SPF, DKIM and DMARC all `pass`.
- [ ] **Step 5: SES refusal.** Send to `bounce@simulator.amazonses.com`: a failure notice reaches the sender's inbox. Then submit from a mailbox while the `ses` route temporarily has a wrong username: the message either stays queued and is delivered once the username is restored, or produces a failure notice in the sender's inbox. Silent loss is a failure. Record whether SES accepts an empty sender.
- [ ] **Step 6: Bans.** Repeated failed logins ban the client address, never the proxy.
- [ ] **Step 7: Idle.** From the Russian test client, hold IMAP IDLE for 32 minutes, then deliver a message. Expected: it is announced on the same connection. Run this alongside other steps.
- [ ] **Step 8: Direct access.** Contabo FWD_SMTP, FWD_SMTPS, FWD_SUBMISSION and FWD_IMAPS are closed from FirstVDS and the Russian test client.
- [ ] **Step 9: Backup.** Nightly at 03:40: stop Stalwart, archive `/opt/stalwart/{etc,data}` to `BACKUP_DIR/stalwart/` (`0700`), start it again even if archiving fails, and delete archives older than 14 days. Prove it by restoring one archive to a temporary directory, starting a second container with no published ports, and reading both mailboxes' message counts. Ask the owner where an off-server copy should go.
- [ ] **Step 10: Restart** Stalwart, Docker's firewall unit and both nginx services. Repeat Step 1's logins and Step 8.
- [ ] **Step 11: Delete the test messages** by their unique subjects, then give the owner the results table.

### Task 7: The switch

**Interfaces:**
- Consumes: Task 6 results all passing; **The owner's explicit go-ahead**

- [ ] **Step 1 (the owner, any time before or after):** read the passwords with `ssh SSH_USER@FILES_HOST_IP`, then add each account to the mail apps: server `mx.le-francais.ru`, IMAP 993 TLS, SMTP 465 TLS, username the full address, "normal password". Keep the old accounts in place.
- [ ] **Step 2: Save the current MX record sets** from G-Core, then change both `le-francais.ru` and `mail.le-francais.ru` MX to `10 mx.le-francais.ru.`, TTL 600. Confirm on both nameservers.
- [ ] **Step 3: Verify.** A message sent from outside to each of the four addresses arrives in Stalwart.
- [ ] **Step 4: Catch-up import** 20 minutes after the change, and again after 24 hours: `rsync`, delta, import, commit, as in Task 5. Expected: imported count equals the delta count, and no message appears twice.
- [ ] **Step 5: Add UptimeRobot port monitors** for `mx.le-francais.ru` 25 and 993, using the existing alert contact.
- [ ] **Step 6: Checkpoint.** Report results and the retirement date (switch date plus 14 days).

**Rollback, any time before Task 8:** restore the saved MX records and keep Stalwart running. After 20 minutes, copy messages received by Stalwart since the switch into the old mailboxes with Dovecot's own delivery tool. Confirm counts before stopping Stalwart.

### Task 8: Retire mail on FirstVDS, 14 days after the switch

**Interfaces:**
- Consumes: **The owner's explicit go-ahead**

- [ ] **Step 1: Check the logs.** No logins to the old mailboxes in the last 3 days, and no new mail delivered there in the last 7. If there are any, report who or what, and wait.
- [ ] **Step 2: Last catch-up import,** then archive both Maildirs to Contabo `BACKUP_DIR/mail-firstvds-final.tar.gz` (`0600`). Compare the archive's file count with the source.
- [ ] **Step 3: DNS.** `mail.le-francais.ru` A to `MAIL_PROXY_IP`; delete `autodiscover.le-francais.ru` and `autodiscover.mail.le-francais.ru`. SPF, DKIM and DMARC stay.
- [ ] **Step 4: Cover the old name.** Reissue Contabo's `mx.le-francais.ru` certificate to include `mail.le-francais.ru`, adding that name to the proxy's port 80 site first. Refresh Stalwart and test a login using the old name.
- [ ] **Step 5: Stop and disable Exim and Dovecot** on FirstVDS. Delete no data. First confirm nothing else there sends through local Exim (cron mail, ISPmanager, PHP).
- [ ] **Step 6: Clean up.** Remove the temporary SSH key from both servers. Ask the owner before deleting `*.dec2026` or `MAIL_WORKDIR`.
- [ ] **Step 7: Update Trello item 2** with the outcome, after showing the owner the text.
