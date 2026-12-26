# Mail Migration: FirstVDS (Exim/Dovecot) to Stalwart Community on Contabo - Design

> **Public copy.** Addresses, accounts, IDs and private paths are replaced by placeholders in capitals, and security configuration is removed.

**Date:** 2026-12-25
**Status:** Approved by the owner 2026-12-25, then amended the same day: FirstVDS shuts down 2026-12-26, so the 14-day overlap is dropped, and `no-reply@mail.le-francais.ru` delivers to `support@mail.le-francais.ru`. See "Changes agreed" in the plan.
**Replaces:** section 3.5 and the mail parts of section 4 in `2026-12-11-online-server-migration-design.md`

Items marked **(call)** are the author's decisions, open to correction. Items marked **(verify)** are assumptions the plan must test before relying on them.

---

## 1. Intent

Move the `.ru` mailboxes off FirstVDS so that server can be retired, without losing mail and without forcing anyone to change app settings on a particular day.

### Goals
1. `support@le-francais.ru` and `support@mail.le-francais.ru`, with their `PERSONAL_ALIAS@` aliases, live on Stalwart Community Edition on Contabo.
2. All existing mail is carried over, including messages that arrive during the switch.
3. Mail works from Russia, where direct connections to Contabo freeze.
4. Outgoing mail leaves through Amazon SES.
5. The old mailboxes stay readable with unchanged settings for 14 days after the switch.

### Non-goals
- Moving the `.ru` websites or creating `pay.le-francais.ru` (other items on the same card).
- Changing how the site, courses or Zulip send mail (they already use SES).
- Importing older mail archives.
- New mailboxes, or addresses on `le-francais.online`.

### This would be a failure
- A message is lost or silently discarded during the switch.
- Stalwart relays mail for strangers.
- Mail works from Europe but stalls in Russia.

---

## 2. What exists today (checked 2026-12-25)

| Address | Alias | Messages |
|---|---|---|
| `support@le-francais.ru` | `PERSONAL_ALIAS@le-francais.ru` | *(removed)* |
| `support@mail.le-francais.ru` | `PERSONAL_ALIAS@mail.le-francais.ru` | *(removed)* |

- **Passwords cannot be carried over**, because the stored format is not supported by Stalwart.
- **Usage:** *(Removed from the public copy: login history.)*
- **The alias filters do nothing.** All messages addressed to the aliases are in the inboxes; the filter folders are empty.
- **Unknown addresses:** `le-francais.ru` rejects them. `mail.le-francais.ru` silently discards them.
- **Contabo (`FILES_HOST_IP`):** Stalwart v1.2.4 is installed in `/opt/stalwart` but stopped. It was provisioned on 11-12 December and has none of the mail received since. Reverse DNS is `mail.le-francais.ru`.
- **Reachability from Russia:** 6 of 6 direct HTTPS downloads from Contabo froze at about 16 KB; 6 of 6 through the mail proxy completed. Mail ports were not tested separately.
- **Mail proxy (`MAIL_PROXY_IP`):** incoming port 25 arrives. **Outgoing port 25 is blocked** by the host. Outgoing 587 and 993 work. The nginx `stream` module is available but not installed.
- **SES (`eu-west-1`):** production access, both domains verified with DKIM and custom bounce domains.

---

## 3. Approaches considered

| | Approach | Trade-off | Result |
|---|---|---|---|
| **A** | Apps and incoming mail both go through the mail proxy | Avoids the throttled route; one server name. Apps stop if the proxy is down, though sending servers normally retry | **Chosen by the owner, 2026-12-25** |
| B | Apps through the proxy, incoming mail direct to Contabo | No proxy dependency for incoming mail, but large messages from Russian senders might stall; needs two names | Not chosen |
| C | Everything direct to Contabo | Simplest, but conflicts with the measured freeze | Ruled out |

SES for outgoing mail was raised by the owner and recommended over direct delivery: existing reputation, and no dependence on the Contabo-Russia route.

---

## 4. Design

### 4.1 A new server name: `mx.le-francais.ru` **(call)**

If `mail.le-francais.ru` moved at the switch, apps using that name would reach Stalwart and fail to log in. A new name avoids this:

- `mx.le-francais.ru` points to the mail proxy. It is the MX target and the server name for mail apps.
- `mail.le-francais.ru` keeps pointing to FirstVDS during the 14 days, so old app settings keep working for reading old mail.
- The switch, and any rollback, is a change to two MX records.

### 4.2 Mail flow

```text
Incoming   sender ------> mx (mail proxy :25) ------> Contabo :FWD_SMTP -> Stalwart
Apps       IMAP/SMTP ---> mx (proxy :993/:465/:587) -> Contabo :FWD_IMAPS/:FWD_SMTPS/:FWD_SUBMISSION -> Stalwart
Outgoing   Stalwart ----> SES eu-west-1 :587 --------> recipient
Internal   between the two domains: stays inside Stalwart
```

### 4.3 mail proxy

- Install `libnginx-mod-stream`. Add a `stream` block forwarding the four ports, with `proxy_protocol on` so Stalwart sees real sender addresses.
- TLS passes through untouched; mail certificates exist only on Contabo.
- Set the idle timeout above 30 minutes, so IMAP connections waiting for new mail are not cut.
- Open the four mail ports in the firewall.
- Add an HTTP/HTTPS site for `mx.le-francais.ru`, following the existing `chat` site, for the Stalwart web interface. `/.well-known/acme-challenge/` on port 80 is forwarded to Contabo.
- The proxy needs its own certificate for that site. Its current certificate setup covers only `.online` through Cloudflare, so this one uses HTTP validation on the proxy, on a path that does not collide with Contabo's challenges **(verify)**. If that proves awkward, the web interface is reached by SSH tunnel instead; mail does not depend on it.

### 4.4 Stalwart on Contabo

- **Version:** pin the image by digest (currently v1.2.4) instead of the moving `v1` tag.
- **Data:** start from an empty store. Move the December store aside; do not delete it. **(call)**
- **Ports:** publish only FWD_SMTP, FWD_SMTPS, FWD_SUBMISSION and FWD_IMAPS, plus 8080 and 4190 on loopback. No POP3 and no unencrypted IMAP. **(call)**
- **Firewall:** only the proxy may reach the mail ports. *(Removed from the public copy: rules.)*
- **Proxy trust:** the proxy's address is trusted and never banned; real client addresses remain bannable.
- **Login on the incoming port must be off.** Test it.
- **Certificate:** `mx.le-francais.ru`, issued on Contabo by the existing webroot method. The deploy hook must load renewed certificates into Stalwart; it currently handles only `mail.le-francais.ru`.

### 4.5 Accounts and addresses

- The two mailboxes and two aliases from section 2.
- New random passwords, one per mailbox, stored root-only on Contabo and never printed in logs or chat. The owner reads them over SSH.
- Standard folders: Inbox, Sent, Drafts, Junk, Trash.
- **No alias filters** **(call):** alias mail stays in the inbox, as it effectively does today.
- **Unknown addresses** **(call):** rejected on both domains, so a mistyped address produces an error for the sender. Exception: `no-reply@mail.le-francais.ru` and `forward@mail.le-francais.ru`, both verified SES senders without mailboxes, accept and discard as today.

### 4.6 Outgoing mail through SES

- New IAM user only for Stalwart, allowed only to send, and only from `@le-francais.ru` and `@mail.le-francais.ru`.
- Relay to `email-smtp.eu-west-1.amazonaws.com:587` with STARTTLS. Mail for the two local domains is delivered internally.
- Each mailbox may send only as its own address and alias.
- SES signs with DKIM and provides aligned bounce domains, which satisfies the current DMARC `reject` policy.
- The `dkim_isp` keys are imported as well, for the direct-delivery fallback. That fallback is manual and first needs `ip4:FILES_HOST_IP` in both SPF records.
- SES probably refuses messages with an empty sender, which mail servers use for failure notices **(verify)**. Stalwart should therefore reject bad mail while the sender is still connected, not accept it and send a notice later.
- No automatic forwarding of outside mail to external addresses.

### 4.7 DNS (G-Core, zone `le-francais.ru`)

| When | Record | Change |
|---|---|---|
| Preparation | `mx.le-francais.ru` A | add `MAIL_PROXY_IP`, TTL 300 |
| Switch | `le-francais.ru` MX | `mail.le-francais.ru` to `mx.le-francais.ru` |
| Switch | `mail.le-francais.ru` MX | `mail.le-francais.ru` to `mx.le-francais.ru` |
| Retirement | `mail.le-francais.ru` A | `OLD_HOST_IP` to `MAIL_PROXY_IP` |
| Retirement | `autodiscover` and `autodiscover.mail` A | delete **(call)** |

SPF, DKIM and DMARC do not change for the SES route.

### 4.8 Moving the mail

1. **First import**, before the switch: copy both Maildirs to Contabo and import them. Record the unique part of each file name, ignoring the flags after `:2,`.
2. **Switch** the MX records.
3. **Catch-up import**, after the MX TTL (600 s) has passed and again after 24 hours and at day 14: import only files not on the recorded list. This does not depend on the import tool detecting duplicates.
4. Exim on FirstVDS keeps running for the 14 days, so mail from senders with stale DNS is still accepted and is picked up by the catch-up imports.

Read/unread state and dates must survive the import **(verify)**. The old Maildirs are only read, never changed.

---

## 5. Checks before the switch

All run through `mx.le-francais.ru` while the MX records still point to FirstVDS.

1. From the Russian test client: IMAP login to both mailboxes, and download of a message larger than 1 MB.
2. From the Russian test client: submit a message with an attachment larger than 1 MB on 465 and on 587.
3. From FirstVDS (whose outgoing port 25 works): deliver to all four addresses through port 25, including one message larger than 1 MB. Stalwart logs FirstVDS's address, not the proxy's.
4. Port 25 offers no login, and refuses to relay to an outside address.
5. A connection to Contabo's four mail ports from anywhere but the proxy fails.
6. Messages sent from both domains to Gmail and to a Russian provider arrive with SPF, DKIM and DMARC passing.
7. Sending as an address the mailbox does not own is refused.
8. An unknown address is rejected; `no-reply@mail.le-francais.ru` is accepted.
9. Message counts per folder match the old server.
10. After a restart of both servers' services, checks 1, 3 and 5 still pass. Rebooting either server also affects the live sites, so a reboot test needs the owner's agreement.

---

## 6. Switch, rollback and retirement

**Switch:** change the two MX records, confirm new outside mail arrives in Stalwart, run the catch-up import. Mail apps can add the new account at any time from preparation onwards: server `mx.le-francais.ru`, IMAP 993 (TLS), SMTP 465 (TLS), full address as username, "normal password". New mail appears only in the new account after the switch.

**Rollback:** point both MX records back to `mail.le-francais.ru`. Then copy any messages Stalwart received back to the old mailboxes; Stalwart keeps running until that is done.

**Retirement, after 14 days:**
1. Confirm from the logs that nobody still logs in to the old mailboxes and that no mail is still arriving there.
2. Run the last catch-up import and archive both Maildirs on Contabo.
3. Apply the retirement DNS changes and stop Exim and Dovecot.

FirstVDS itself is not switched off here: it still serves the `.ru` sites.

---

## 7. Left to the plan

- Exact Stalwart settings and API calls. `ADMIN_HOME/provision_stalwart.py` is a starting point, not a finished script.
- Import tool: `vandelay` is already on Contabo; anything that meets section 4.8 is acceptable.
- Backups of the Stalwart store. After retirement it is the only live copy, so the plan includes a nightly backup with 14 days kept, and asks where an off-server copy should go.
- Monitoring: an UptimeRobot port check on `mx.le-francais.ru` 25 and 993.
