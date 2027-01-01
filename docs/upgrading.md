# Upgrading

For the administrator upgrading an existing installation. Before:
[Installation](installation.md). Next: [Configuration](configuration.md).

A module update is not safely reversible by putting the old code back. Migrations can
rename columns, remove views and metadata, and drop tables. Before every upgrade, make a
backup of **both PostgreSQL and Odoo's filestore**, restore it once on an isolated
scratch environment, and keep the exact old source and image references needed to run
it.

## Upgrade runbook

### 1. Drain the service and record the release

Choose a maintenance window. Let ordinary calls finish, stop the relay, stop Odoo's HTTP
and cron workers, and leave PostgreSQL running for the backup. Make the reverse proxy
answer `503` while Odoo is down; providers can then retry their callbacks. Stopping the
relay disconnects its live calls. Stopped before Odoo and with its stop timeout of 120
seconds, it delivers their transcripts first; a relay that is killed, or stopped after
Odoo, loses them. See [Operating it](relay.md#operating-it).

Record all of the following in the backup's manifest:

- the source tag and full commit (`git describe --tags` and `git rev-parse HEAD`);
- the Odoo and relay image names and immutable digests (`docker image inspect`);
- the Odoo Python environment, including the `voiceml` package version;
- the database name, filestore location, and installed VoiceML add-ons and versions.

### 2. Back up PostgreSQL and the filestore

The commands below use the development Compose service names as an example. Adapt them
to the production host; do not run them against the development stack and assume that
proves a production backup. Set `DB` to the production database and choose an encrypted,
access-controlled backup directory outside the host:

```bash
export DB=odoo
export BACKUP=/secure-backups/voiceml/$(date -u +%Y%m%dT%H%M%SZ)
mkdir -p "$BACKUP"
chmod 700 "$BACKUP"

# Odoo and the relay are stopped; PostgreSQL is still running.
docker compose exec -T db pg_dump -U odoo --format=custom "$DB" \
  > "$BACKUP/postgres.pgdump"
docker compose run --rm --no-deps --entrypoint tar odoo \
  -C /var/lib/odoo/filestore -cf - "$DB" > "$BACKUP/filestore.tar"
```

The filestore is `/var/lib/odoo/filestore/<database>` in the supplied image. It contains
recordings, MMS attachments, and other binary content that a SQL dump does not contain.
Also record a content manifest before the upgrade:

```bash
docker compose run --rm --no-deps --entrypoint bash odoo \
  -c 'cd /var/lib/odoo/filestore/"$1" && find . -type f -print0 | sort -z | xargs -0 -r sha256sum' \
  _ "$DB" > "$BACKUP/filestore.sha256"
sha256sum "$BACKUP/postgres.pgdump" "$BACKUP/filestore.tar" \
  > "$BACKUP/archive.sha256"
```

Database dumps and filestores contain customer data and provider credentials. Encrypt
them in transit and at rest, restrict access, and copy them off the source host.

### 3. Prove that the backup restores

On an isolated scratch host or Compose project, with no provider, mail, or
public-webhook access, restore into an empty database and empty filestore:

```bash
docker compose exec -T db createdb -U odoo "$DB"
docker compose exec -T db pg_restore -U odoo --no-owner --dbname="$DB" \
  < "$BACKUP/postgres.pgdump"
docker compose run --rm --no-deps --user root -v "$BACKUP":/backup:ro \
  --entrypoint bash odoo \
  -c 'mkdir -p /var/lib/odoo/filestore/"$1" && tar -C /var/lib/odoo/filestore/"$1" -xf /backup/filestore.tar --strip-components=1 && chown -R odoo:odoo /var/lib/odoo/filestore' \
  _ "$DB"
```

`pg_restore` reads the custom dump directly; do not pipe its contents through a text
tool. Compare the restored files using the same relative-path checksum command as in the
backup, with `diff -u` against `filestore.sha256`. Start the **recorded old
source/image** on scratch with cron disabled (for example `--max-cron-threads=0`), or
use `odoo shell` for verification. Query representative calls, messages, and companies,
and read a known attachment or recording to prove that its database row and filestore
content agree. The restore is not ready merely because `pg_restore` exited 0.

### 4. Apply and validate the update

Only after that restore succeeds, bring the Python package up to date in Odoo's
environment, then restart Odoo and upgrade the modules:

```bash
pip install --upgrade "voiceml>=0.9.9" packaging
```

With an older package Odoo stops the upgrade with "External dependency version mismatch"
and the version it found. Odoo reads the version with the `packaging` package, which the
official image does not have.

Update the code, restart Odoo with
`-u voiceml_connector,voiceml_crm,voiceml_twilio_phone` (leave out the add-ons that are
not installed), and restart the relay. Keep the service in maintenance until the upgrade
log is clean, the module versions are the expected ones, representative records and
filestore objects open, and signed provider smoke checks pass. Then resume normal Odoo
workers and the relay and remove the proxy's maintenance response. Stop and roll back on
a migration exception, unexpected data mismatch, missing filestore content, or failed
critical call/message check.

### 5. Roll back by restoring the matched backup

After a destructive migration, **rollback means restoring the pre-upgrade backup**. Do
not start the old code against the new or partially migrated database, and do not try to
reverse dropped tables with ad-hoc SQL.

1. Stop the relay and every new Odoo worker. Preserve the failed database, filestore,
   logs, and image references separately for diagnosis.
2. Restore PostgreSQL into a clean database (or drop/recreate the maintenance database
   only after the failed copy is preserved), then restore the matching filestore. Both
   must come from the same backup generation.
3. Repeat the attachment/recording and record checks. Deploy the exact old source
   commit, image digests, and Python dependency versions recorded in the manifest.
4. Start the old stack with cron/public access still disabled, verify its module
   versions and critical records, then enable workers and provider access. Reconcile
   provider callbacks received after the maintenance window before treating recovery as
   complete.
5. Revert any provider-console routing or TwiML App changes separately. A database and
   filestore restore does not change provider-side configuration. In particular, the
   19.0.2.0.0 migration itself leaves provider routing unchanged, but the manual routing
   actions described below do not.

Keep the known-good backup until the old or replacement release has passed validation.
Restoring an older filestore over a newer database (or the reverse) can permanently
orphan recordings and attachments.

## From Odoo 19

The connector for Odoo 20 has no steps for databases of earlier connector versions:

1. On Odoo 19, update the connector to its latest version from the `19.0` branch, and
   follow the notes below for the versions you pass.
2. Upgrade the database to Odoo 20 with Odoo's upgrade service, as for any Odoo
   database. This step has not been tried with the connector yet: test it on a copy.
3. Run the connector from the `20.0` branch, with
   `-u voiceml_connector,voiceml_crm,voiceml_twilio_phone` (the add-ons installed).

What is different on Odoo 20:

- It needs PostgreSQL 16 or later.
- Odoo's own **Call** button on a phone field calls through VoiceML for VoiceML users,
  where Odoo 19 had a second button beside it. It still opens the device's phone for
  everyone else, and for a user with neither a browser phone nor a VoiceML Phone.
- The access rights and the rules on which records a user sees are one list,
  `security/ir.access.csv`. It is updated with the module.

A database that is already on Odoo 20 gets, with the update to 20.0.2.37.0 or later, the
two repairs described below under 19.0.2.34.0 and 19.0.2.35.0. With the update to
20.0.2.45.0 it gets what is described under 19.0.2.45.0: one relay session per call, and
the same table for a connector and a relay of different releases. With the update to
20.0.2.46.0 it gets the labels and messages described under 19.0.2.46.0, and with the
update to 20.0.2.47.0 the SIP calling on Twilio described under 19.0.2.47.0, and with
20.0.2.48.0 the queue fixes described under 19.0.2.48.0, and with 20.0.2.49.0 the
security fix for desk-phone calls described under 19.0.2.49.0: upgrade from 20.0.2.47.0
or 20.0.2.48.0 soon. With 20.0.2.50.0 it gets the queue fixes described under
19.0.2.50.0.

## Upgrade notes by release

Odoo runs the migrations of every release between the installed one and the new one, in
order, so an upgrade can pass several releases at once. Read the notes from the release
you have upwards, and do what each asks after the upgrade.

### Upgrading to 19.0.1.1.0

This and the sections below are about updates on Odoo 19.

The migration updates the "own calls" record rule on existing databases, so that
ring-group members can read the calls that rang them. The rule is loaded once and never
overwritten by a plain module update, which is why a migration carries the change. New
databases get the rule at installation.

### Upgrading to 19.0.2.0.0

`voiceml_connector` 19.0.2.0.0 and `voiceml_twilio_phone` 19.0.2.0.0 replace the SIP
browser phone with the provider's RTC SDK; see [Browser phone](browser-phone.md). The
migration:

- moves the settings of the Twilio add-on (**Twilio Browser Transport**, the API key SID
  and secret, the TwiML App SID) to the connector's **Browser Phone** settings;
- merges **Ring VoiceML Browser** and **Ring Twilio Browser** into **Ring Browser
  Phone**: a user who rang in the browser in a company, under either flag, still does;
- drops the SIP domain, credential list and credential tables, so no SIP password stays
  in the database, and the tables of the old pending browser calls and Twilio dial
  tickets;
- retires `voiceml_twilio_inbound`, whose work is now done by the connector. Its
  directory is gone from the repository; Odoo logs two warnings once, that its manifest
  is missing.

For `voiceml_twilio_phone` itself: its own model and settings are gone, and so are its
routes `/voiceml/webhook/twilio/status` and `/voiceml/webhook/twilio/dial`; the
connector's `/voiceml/webhook/phone/*` routes do their work.

After the upgrade:

1. **In a company using VoiceTel** the browser phone is off. Create a signing key on the
   account, enter it with a TwiML App under **Settings › VoiceML › Browser Phone**,
   switch on **Browser Phone** and press **Route Browser Calls to Odoo**; see
   [Configuration](configuration.md#7-the-browser-phone). Until then users have
   click-to-call by callback.
2. **In a company using Twilio** the phone keeps working: `voiceml_twilio_phone` still
   answers the TwiML App's old address, `/voiceml/webhook/twilio/app`. Press **Route
   Browser Calls to Odoo** to move the app to the new address,
   `/voiceml/webhook/phone/app`.
3. The upgrade changes nothing on the provider, and the SIP credentials stay on the
   account. 19.0.2.0.0 itself dropped the SIP tables and did not answer
   `/voiceml/webhook/sip`, but current versions answer that route. With VoiceTel, a SIP
   domain whose Voice URL points at `/voiceml/webhook/sip` routes calls from a
   registered extension with an assigned **User** through Odoo and logs them (unknown,
   unregistered or unassigned callers are refused). To point a domain at Odoo or set
   this routing after the upgrade, open **VoiceML › Configuration › SIP › Domains**,
   open the domain and press **Route Calls to Odoo**: it sets the domain's Voice URL to
   `/voiceml/webhook/sip` and its status callback to `/voiceml/webhook/call-status` (the
   company's base URL must start with `https://`). From 19.0.2.38.0, load credentials
   with **Load SIP Configuration** and change or delete them under **VoiceML ›
   Configuration › SIP › Domains** and **Credential Lists** (see [SIP](sip.md)), or do
   so in the provider's console. Their passwords cannot be read back: give a phone a new
   one with **New Password**.

Phone favourites that the SIP phone stored in the browser move to the browser phone: the
upgrade records where they were, and each browser moves its own the first time it signs
in.

### Upgrading to 19.0.2.2.0

`voiceml_connector` 19.0.2.2.0 adds calls between colleagues from the browser phone and
Do Not Disturb; see [Browser phone](browser-phone.md#calls-to-a-colleague). The
migration updates the "own calls" record rule of an existing database, so that the
colleague an internal call rang can read it.

After the upgrade, press **Route Browser Calls to Odoo** again under **Settings ›
VoiceML › Browser Phone** in each company with a browser phone. It adds the TwiML App's
status callback, `/voiceml/webhook/call-status`, from which a call to a colleague gets
its final status. Until then such a call may keep a status short of its final one.

### Upgrading to 19.0.2.8.0

The migration puts the texts sent and received before 19.0.2.8.0 in the browser phone's
conversations by naming their number. A text whose number it cannot name stays out of
them.

### Upgrading to 19.0.2.34.0

The migration leaves one default caller ID per company before the module adds a unique
index on it. A validated caller ID wins over an unvalidated one; otherwise the oldest
stays the default. Check the default caller ID of each company after the upgrade.

### Upgrading to 19.0.2.35.0

The migration gives automatically created SMS contacts their company. A contact named
after its number, with no company, whose texts through the connector all belong to one
company, is moved to that company. Named contacts, and numbers that texted more than one
company, are left as they are.

### Upgrading to 19.0.2.44.0

No migration and nothing to do after the upgrade. The apps have new names in the Apps
list: **VoiceML Connector** is now **VoiceML/TwiML connector** and **VoiceML Twilio
Phone** is now **VoiceML/TwiML Phone** (`voiceml_crm` 19.0.1.2.0 and
`voiceml_twilio_phone` 19.0.2.2.0 change their store pages only). The technical names
(`voiceml_connector`, `voiceml_crm`, `voiceml_twilio_phone`), menus, groups, settings
and data are unchanged.

### Upgrading to 19.0.2.45.0

No migration. The call log gets two fields for system administrators, and agent calls a
new outcome, `disconnected`: the relay lost the session's connection while the call was
not over. Until now such a session was stored as `completed` when the provider or the
relay closed the connection as going away (code 1001), and as `error` when the
connection dropped.

From this release a call has one relay session at a time; see
[One session per call](relay.md#one-logical-session-one-socket-at-a-time). This needs
both the connector and the relay of this release, but they can be upgraded in either
order, and the runbook's order (Odoo, then the relay) is fine:

| Connector | Relay | What happens                                                                                                                                |
| --------- | ----- | ------------------------------------------------------------------------------------------------------------------------------------------- |
| new       | new   | One session per call. A lost connection is stored as `disconnected`, and the provider may connect again                                     |
| new       | old   | As before the upgrade: the old relay names no session, so its calls are not held, and it reports a lost connection as it did                |
| old       | new   | As before the upgrade: the old connector skips the session's id. The relay reports a lost connection as `error`, which that connector knows |

While relays of both kinds run side by side, a relay that names no session is refused a
call that a named session holds.

### Upgrading to 19.0.2.46.0

No migration and nothing to do after the upgrade. Some labels and messages no longer say
VoiceML where the company's voice provider, VoiceTel or Twilio, is meant:

| Before                                               | Now                                                                |
| ---------------------------------------------------- | ------------------------------------------------------------------ |
| **Voice Provider**: VoiceML                          | **Voice Provider**: VoiceTel                                       |
| **VoiceML Account SID**                              | **Account SID**                                                    |
| **Send SMS via VoiceML**                             | **Send SMS via the Voice Provider**                                |
| Set the VoiceML Account SID and API key first.       | Set the Account SID and API key first.                             |
| Odoo's base URL must use https for VoiceML.          | Odoo's base URL must use https for the voice provider.             |
| Choose a default VoiceML number and use an https …   | Choose a Default SMS Number and use an https base URL.             |
| Attachments require VoiceML SMS for this company.    | Attachments need Send SMS via the Voice Provider for this company. |
| VoiceML client error.                                | Voice provider client error.                                       |
| Activation codes are available on VoiceML only.      | Activation codes are available with VoiceTel only.                 |
| **Call** beside a phone number: Call through VoiceML | Call with the browser phone or your phone                          |

The help texts of **Video Calls Between Colleagues** and of an extension's credential
list say VoiceTel in the same way. The stored values (`voiceml` and `twilio` for the
provider), the field names, the menus, the groups and all data are unchanged. An export
or import template that names a company field by its label needs the new one: **Voice
Provider Account SID** (shown as **Account SID** in the settings) and **Send SMS via the
Voice Provider**.

### Upgrading to 19.0.2.47.0

No migration and nothing to do after the upgrade. SIP extensions are now rung, called
and logged on Twilio as they are with VoiceTel: a user's preferred extension rings with
their phone and browser, the browser phone calls extensions, and a domain with **Route
Calls to Odoo** routes a desk phone's own calls through Odoo and logs them.

Twilio does not say which extensions are registered, so on Twilio Odoo takes a call from
an extension only into a domain without an IP access list for calls: Twilio has then
authenticated the caller with the credential of the extension it names. A call into a
domain with such a list is refused. With VoiceTel nothing changes: the extension must be
registered.

### Upgrading to 19.0.2.48.0

No migration and nothing to do after the upgrade. Queue fixes:

- A pick-up that never reached the provider no longer keeps the caller from every other
  agent until the queue's wait timeout: it is given up after 45 seconds, or at once when
  its agent turns on Do Not Disturb or can no longer take calls.
- Queue webhooks wait up to five seconds for an entry another request holds instead of
  answering with an error, which could drop the caller, and the one-minute clean-up no
  longer undoes its whole run when a webhook changed one entry meanwhile.
- The browser phone reads the queues again after Odoo's live connection comes back.
- **Duplicate** on a queue names the copy "… (copy)" instead of failing on the unique
  name.

### Upgrading to 19.0.2.49.0

No migration. **Security fix for calls placed from a desk phone through Odoo**, most of
all with Twilio; upgrade from 19.0.2.47.0 or 19.0.2.48.0 soon.

From 19.0.2.47.0, Odoo checked a desk phone's call against the domain named in the
caller's own `From`, and on Twilio trusted Odoo's copy of that domain's IP access lists.
A device let in by IP on one domain could name another domain and any extension, and be
logged as that extension's user with their caller ID. Now:

- The domain is the one the provider says the call arrived on (`SipDomainSid`); a call
  that names no domain of the company is refused. A domain made at the provider must be
  loaded into Odoo (**Load SIP Configuration**) before its phones' calls are taken.
- On Twilio, Odoo asks Twilio at each call whether the domain has an IP access list for
  calls, and refuses the call when it has one or Twilio cannot answer.
- A user name found in two of the domain's credential lists for calls is refused.

### Upgrading to 19.0.2.50.0

No migration and nothing to do after the upgrade. Follow-up queue fixes:

- Other agents' panels now offer **Pick up** for a pick-up that never reached the
  provider (after 45 seconds, or at once when its agent turned on Do Not Disturb), as
  19.0.2.48.0 described; before, only the one-minute clean-up gave it back.
- A caller whose given-up pick-up reaches the provider late is put back in the queue
  instead of being sent to the fallback.
- A pick-up re-checks the caller under the entry's lock once the provider has answered,
  so a timeout or fallback decided meanwhile is not missed.
- The clean-up also leaves an entry to its next run on a deadlock or lock timeout,
  instead of undoing its whole run.

### Upgrading to 20.0.2.51.0

No migration and nothing to do after the upgrade. Agent calls now send
`applicationReconnect="true"` on both provider profiles. A dropped ConversationRelay
socket can reconnect with the same provider `sessionId`; Odoo hands the call to the new
socket immediately, and the relay restores its checkpoint instead of starting a new
conversation. The relay and connector can still be upgraded in either order, but full
reconnect state restoration requires both sides of this release.

### Upgrading to 20.0.2.52.0

No migration and nothing to do after the upgrade. A reconnect whose setup times out or
is cancelled now releases its possible lease without replacing the previous conversation
checkpoint with an empty result.

### Upgrading to 20.0.2.53.0

No migration and nothing to do after the upgrade. Agent recording requests now run after
the start transaction commits, so a slow provider cannot hold the call's row lock or
delay its webhooks. Failed requests release their reservation for a later retry.

### Upgrading to 20.0.2.54.0

No migration and nothing to do after the upgrade.

- With **Record Browser Calls** set to **Always**, a queue call picked up in the browser
  is now recorded from the answer, like every other call answered there; before, queue
  pickups were not recorded.
- **Load SIP Configuration** and **Sync Account** no longer fail on an IP address made
  at the provider without a description: Odoo uses the address as its description. When
  Odoo cannot store what the provider sent for one kind, the load reports it on that
  kind's line and still loads the others.

### Upgrading to 20.0.2.55.0

No migration. Upgrade the relay together with Odoo; either can go first.

- A relay reconnect during a tool call no longer resumes with a tool call that has no
  answer, which the language model refuses and which ended the call. The cut call is
  answered "interrupted; it may have run".
- A reconnect is matched by call as well as by the provider's session id, so it can
  never take over another call's conversation.
- An ordinary hangup no longer tries to save a conversation checkpoint Odoo would
  refuse, and Odoo deletes a call's checkpoint when the call ends. Checkpoints nested
  more than 32 levels deep are refused.
- A failure while starting an agent call's recording no longer makes the relay's start
  fail after Odoo had granted it.

### Upgrading to 20.0.2.56.0

No migration and nothing to do after the upgrade (connector 20.0.2.56.0, VoiceML CRM
20.0.1.4.0).

- A lead, or another record with a responsible user, made by **Create a Record From
  Calls**, from an inbound text or by an agent's `create_record` no longer belongs to
  the technical user that created it. It belongs to the number's **Ring User**, or to
  nobody, unless **Default Values** sets `user_id`. Records made before keep their
  owner: reassign the technical user's leads if you have any.
- Merging leads moves their calls to the lead that is kept, and deleting a lead unlinks
  its calls.

### Upgrading to 20.0.2.57.0

No migration and nothing to do after the upgrade.

- With Twilio, pictures and files of an inbound MMS are stored as attachments again.
  Twilio answers a media request with a redirect to its CDN, which Odoo refused, so only
  a link was posted. The CDN is fetched without the account's credentials. The provider
  profiles have a new key, `media_hosts`.
- A reply from the browser phone no longer follows a contact that has moved to another
  company: it stays in the panel's company and goes out from its number.

### Upgrading to 20.0.2.58.0

No migration and nothing to do after the upgrade.

- A ring group whose members have several ways to be rung no longer fails: one `<Dial>`
  holds at most ten legs on both providers, so every member who can be rung gets one,
  then their other phones fill what room is left. Before, a group of six members with a
  phone and a browser phone already went over the limit and the call was not put
  through.
- A ring group's voicemail now reaches, and its call is visible to, members who were in
  Do Not Disturb or had nothing to ring.
- A recording whose download hits a broken redirect is retried, instead of being given
  up as "too large".

### Upgrading to 20.0.2.59.0

No migration and nothing to do after the upgrade. The browser phone's script changes:
users reload Odoo to get it.

- A tab that takes over the phone when the tab holding it is closed now reads the
  server's state: a call left on hold there shows **Resume**, and the token is a new
  one. Before, it used what it read when it was opened, possibly hours earlier.
- A browser phone that fails to start (its script does not load, or the sign-in fails)
  tries again by itself, from 2 s up to every minute, instead of staying **Offline**
  until **Reconnect** or a reload.
- A conference invitation shows only in tabs working in the conference's company, where
  **Accept** can find it.
- A parked call whose pickup does not get through in the browser is free again for
  colleagues at once, instead of after two minutes.

### Upgrading to 20.0.2.60.0

No migration and nothing to do after the upgrade. The browser phone's script changes:
users reload Odoo to get it.

- **Continue this call in this tab** with a slow provider: when the call reaches the
  hold queue after the asking tab stopped waiting (15 s), that tab now takes it over
  after all, instead of leaving the caller on hold behind "The other tab did not hand
  the call over." A request that reaches the tab with the phone too late moves nothing.
- **Practice** cannot be switched on while a call is being dialed or a queue caller
  picked up: it released the device the provider was about to ring.

### Upgrading to 20.0.2.61.0

No migration. **Security fix**: upgrade if a SIP domain has **Route Calls to Odoo** on
VoiceTel.

- A desk phone's call through Odoo (**Route Calls to Odoo**) is now refused, on VoiceTel
  as on Twilio, when its domain has an IP access list for calls or an IP record sends
  calls to it. Both providers let such calls in without a password, whatever extension
  they name. Before, on VoiceTel, Odoo trusted any extension that was registered, so a
  device in the list's address range could call as another user with their caller ID.
  Odoo asks the provider at each call and refuses the call when it cannot answer.
- After the upgrade: desk phones whose calls go through Odoo need a domain that admits
  calls by credentials only, with no IP access list for calls and no IP record. Odoo
  refuses the calls of its extensions on any other domain.

### Upgrading to 20.0.2.62.0

No migration and nothing to do after the upgrade.

- A new SIP user name, in **New Extension** or a new credential, has letters, digits or
  `. _ ~ ! $ & ' ( ) * + = , -` only and does not start with `+`. Before, `?` and other
  characters were accepted, and the extension could then neither call through Odoo nor
  be called, and a name such as `+15551234567` was dialed as a phone number. User names
  already at the provider still load.
- **New Extension** checks the user name before it makes a credential list at the
  provider: a refused name no longer leaves an empty list there.
- When a SIP record made with its parts fails half way for another reason than the
  provider's refusal (for example an answer without a SID), the parent made at the
  provider is taken back too. When it cannot be, the error says to load the SIP
  configuration.

### Upgrading to 20.0.2.63.0

No migration. Load the SIP configuration once after the upgrade to see the lists below.

- A domain's **Credential Lists for Calls** and **IP Access Lists for Calls** now also
  show the lists mapped under **Auth › Calls** at the provider, as both providers'
  consoles map them. Before, Odoo did not show them, and with **Route Calls to Odoo**
  refused the calls of extensions in such a credential list. A list taken away in Odoo
  is now removed from both sets.

### Upgrading to 20.0.2.64.0

No migration and nothing to do after the upgrade.

- A caller who presses nothing at a phone menu hears it again, three times in all, then
  "Goodbye.". Before, the call ended in silence after the **Gather Timeout**.
- A menu that an option opens can no longer be deleted (remove the option first). An
  option whose user was deleted is no longer announced, and its key replays the menu
  with the invalid message, instead of hanging up in silence.
- A menu or an app can no longer move to another company while a number answers with it,
  and a number can no longer be set to another company's menu or app. Its calls failed
  with an application error.

### Upgrading to 20.0.2.65.0

No migration and nothing to do after the upgrade.

- A phone menu's **Dial a Number** option that is busy, not answered or fails now says
  "Sorry, that number did not answer." and plays the menu again. Before, the call ended
  in silence.

### Upgrading to 20.0.2.66.0

No migration. The browser phone's script changes: users reload Odoo to get it.

- **Call** on a lead or contact reads the number in the record's country, by browser
  phone and by callback. Before, a number written without its country code (an import,
  the website form) was read in the company's country: a Belgian lead's `0470 12 34 56`
  was dialled as a French number by a company in France.
- A call placed from a contact's form or activity is logged and noted on that contact,
  also when other contacts share its number. Before, it went to the oldest of them.
- Merging leads of different companies (VoiceML CRM) no longer moves a call into the
  other company's lead: such calls are left unlinked.

### Upgrading to 20.0.2.67.0

No migration. Existing targets and settings are kept as they are.

- **Target Model** and **Default Values** (agents, numbers, inbound SMS) can only be set
  by someone allowed to create such records, to write those fields, and to read a record
  a default points at. They are created later with elevated rights, for a webhook or an
  agent; before, a VoiceML Administrator could have records made in a model they had no
  rights on. An agent's `create_record` now runs in the call's company.
- **Transcribe and Summarize Recorded Calls** and the **Speech-to-Text Model** can now
  be changed only by a system administrator, like the LLM base URL: they decide whether
  call audio goes to the model API.
- The recorded-call analysis counts an attempt, and saves it, before it sends anything.
  A job stopped by the worker's time limit used to start over with the same calls and
  pay for their transcription again on every run.

### Upgrading to 20.0.2.68.0

No migration and nothing to do after the upgrade.

- A conference whose host's browser leg fails before it joins is now ended at the
  provider. Before, Odoo marked it done and the other party, and any invited numbers,
  stayed in a silent room.
- A participant removed before its leg joined the room is hung up, and put out should it
  join after all. Before, it could join unlisted and listen.
- A call picked up from parking or resumed from hold is no longer dropped when the
  provider asks the queue's wait URL just before the new browser leg connects.
- Two invitations at once can no longer take a conference past ten participants, and a
  call moved to a conference is audio only.

### Upgrading to 20.0.2.69.0

No migration and nothing to do after the upgrade.

- An invited number or colleague's phone that is still ringing when Odoo gives it up
  (after five minutes; VoiceTel lists only joined participants) is now hung up, so it
  cannot join the room unnoticed later.
- Invitations go to the conference by its SID once Odoo knows it. By its name, a room
  that had ended without Odoo noticing was started anew at VoiceTel, untracked.

### Upgrading to 20.0.2.70.0

No migration and nothing to do after the upgrade.

- A user's **VoiceML Phone**, voicemail greeting, Do Not Disturb, screening, ring
  timeout and outgoing caller ID can now be read only by that user (in their
  preferences) and by VoiceML administrators. Before, any internal user could read every
  colleague's, their personal mobile number included.
- The **LLM Model** can now be changed only by a system administrator, like the LLM base
  URL: it decides which model receives call transcripts.

### Upgrading to 20.0.2.71.0

No migration and nothing to do after the upgrade.

- Queue callers on VoiceTel are no longer refused at random. VoiceTel sometimes
  compressed an answer twice when it relayed the request between its servers, Odoo could
  not read it, and the caller took the queue's fallback as if the provider had refused
  the call (a burst of callers made it likely). Odoo now asks the provider for
  uncompressed answers. A dequeue could fail the same way and is fixed too.

### Upgrading to 20.0.2.72.0

No migration and nothing to do after the upgrade. Existing numbers keep their timezone.

- A new number's business hours default to the company's timezone (that of its contact),
  instead of UTC.
- Documented: an evening that runs past midnight keeps the number open into a holiday's
  early hours; users who see a call can play its audio and read its transcript; and on
  VoiceTel any device authenticated on a domain can call through Odoo as any extension
  of it.

### Upgrading to 20.0.2.73.0

A migration records the time of the upgrade (`voiceml_connector.relay_binding_since`);
nothing to do after it. **Upgrade the relay first, then Odoo.**

- Each agent call's relay URL now carries a secret of that call (`?t=…`). The relay
  passes it back to Odoo when a session starts, and Odoo refuses a session whose secret
  is not the call's. Before, one captured handshake signature was valid for every call
  of the company.
- **Order:** the new relay works with an older Odoo, which sends no secret. An older
  relay with the new Odoo cannot start agent calls: it accepts the handshake but does
  not pass the secret back, so Odoo refuses the session. Deploy the relay from this
  release first, then upgrade the module. Agent calls logged before the upgrade have no
  secret and still start (the migration records the moment); any call logged after it
  must carry its own.
- The secret is in the relay URL's query: do not log query strings at the TLS proxy in
  front of the relay.

### Upgrading to 20.0.2.74.0

No migration and nothing to do after the upgrade, except to choose a language.

- **Settings › VoiceML › Account › Spoken Language** is new: the language callers hear
  the built-in prompts in. Empty, it is the company's own language (that of its
  contact). See [Spoken language](configuration.md#spoken-language).
- The prompts are translated into Spanish, French, German, Portuguese (Brazil), Italian
  and Dutch, and each `<Say>` then carries the language (for example `fr-FR`).
- **What changes at once:** a company whose contact's language is one of these six now
  hears its prompts in that language, by a voice of that language, also for menus and
  numbers whose texts were left at their English defaults. To keep English, set **Spoken
  Language** to English. Texts administrators wrote are spoken as written.
- Every other company hears what it heard before.
- The prompts a user hears on their own phone (the call check, click-to-call, call
  screening) follow the company's language too, no longer the user's.
- A contact created from an unknown caller gets the company's spoken language, or
  English, instead of no language; a CRM lead from it follows.

### Upgrading to 20.0.2.75.0

No migration and nothing to do after the upgrade.

- **Only system administrators can write a Python app's code.** A VoiceML administrator
  who is not one can still use, route to and rename existing Python apps, and write
  markup and method apps.
- An app's document is limited to 64 KB, and a template's `*` and `**` are bounded;
  `lipsum` is gone. Webhook fields lose the characters XML 1.0 cannot carry.
- A database conflict in a method app makes Odoo run the request again, instead of
  hanging up.
- A menu's or number's default text stored in one spoken language is spoken in the
  current one when the company's language changes.

### Upgrading to 20.0.2.76.0

No migration and nothing to do after the upgrade.

- A call's status could be lost when its status callback raced the request that logged
  the call (for example a caller hanging up while Odoo put them in a queue): the call
  then stayed in progress, with no end or duration. The number, SIP and status webhooks
  now run again in a fresh transaction when that happens.

### Upgrading to 20.0.2.77.0

No migration and nothing to do after the upgrade.

- A call to a SIP number or extension that was not answered (no answer, busy, failed)
  ended with the provider's "an application error has occurred" message: Odoo answered
  the `<Dial>` action with an empty `204`, which the providers read as a broken
  document. It now hangs up cleanly.
- A missed-call notice was skipped when another request was updating the same call at
  that moment. The dial action now waits for it.

### Upgrading to 20.0.2.78.0

No migration and nothing to do after the upgrade.

- A new scheduled job, "VoiceML: read unfinished call statuses", reads from the provider
  the status of calls that still have no final status 15 minutes after they were logged.
  A click-to-call that failed at once, before Odoo logged it, used to stay in progress
  for good.
- Calls logged in the day before the upgrade that never got a final status are read too.

### Upgrading to 20.0.2.79.0

No migration and nothing to do after the upgrade.

- A blind transfer from the browser phone could hang up the caller: the provider asks
  Odoo where the caller goes before the transfer is saved (VoiceTel always does), and
  Odoo found no destination yet. The destination now travels in the transfer URL
  (`?user=` or `?number=`, marked by Odoo with `t`). A transfer started before the
  upgrade still reads it from the call.
- A transfer or a join holds its rows until it is saved, so the dial action it sets off
  is retried instead of ending the call under it. Two transfers of the same call at
  once: the second is refused with "Your calls are busy. Try again in a moment."

### Upgrading to 20.0.2.80.0

No migration and nothing to do after the upgrade.

- The queue clean-up ("VoiceML: redirect queue callers whose wait timed out") goes
  company by company, up to 100 entries each per run, and saves each company's results
  before asking the next company's provider. A provider that does not answer is left for
  the next run after its first failure, instead of being asked about every entry, 15
  seconds each. One company's slow or unreachable provider no longer holds up the
  clean-up of the others, which could leave ended entries open and their queues full.

### Upgrading to 20.0.2.81.0

No migration and nothing to do after the upgrade.

- Under **Record Browser Calls** **Always**, the part of a call after a blind transfer
  or a join from the browser phone was not recorded when the call was internal (a
  colleague's call) or outbound, yet the panels showed it as recorded by the company.
  The transfer's `<Dial>` and the joined room now record it, as they do for a number
  with **Record User Calls**, into **Recording After Transfer**.

### Upgrading to 20.0.2.82.0

No migration and nothing to do after the upgrade.

- A provider's retry of a queue number's webhook, sent while the first request was still
  putting the caller in the queue, could hang the caller up: the retry could not see the
  entry the first request had just saved. It now runs again and replays the stored
  document.

### Upgrading to 20.0.2.83.0

No migration and nothing to do after the upgrade.

- During a transfer, a join or a hold from the browser phone, the browser leg's dial
  action could be answered with an error while Odoo was still saving the control; the
  provider then played "an application error has occurred" to the user. It now waits up
  to five seconds for the control and never answers with an error.

### Upgrading to 20.0.2.84.0

No migration and nothing to do after the upgrade.

- The queue panel numbered a caller already ringing an agent, so the callers after them
  showed one place too far back, with a longer estimate than they heard. Positions are
  now the provider's: a caller ringing an agent shows a phone instead of a number.
- The queue's `agent-left` callback and the controls on a queue call wait up to five
  seconds for a row another request holds, as the other queue webhooks do, instead of
  failing at once.
- Corrected in the docs: the provider queue gets the queue's own **Maximum Size**, and a
  caller who hangs up is let go rather than sent to the fallback.

### Upgrading to 20.0.2.85.0

No migration and nothing to do after the upgrade.

- **Sync Account** registered the apps at the provider first. When a later step failed
  (the caller ID list, for one), Odoo forgot the Applications it had just created and
  the next sync created them again. The apps now come after the numbers and caller IDs,
  and an Application already pointing at an app is used rather than duplicated. Two
  syncs of the same account at once: the second is refused.
- The number and caller ID lists are read within the same page limit as the SIP
  configuration: a list that does not end changes nothing.
- An account that already has duplicate Applications from earlier failed syncs keeps
  them; delete the extra ones at the provider (each points at
  `/voiceml/webhook/app/<id>`).

### Upgrading to 20.0.2.86.0

No migration and nothing to do after the upgrade.

- A transfer or a join from the browser phone saved part of its changes (the call's
  transfer details) only after the provider had moved the party. When another request
  changed the call meanwhile, Odoo ran the transfer again and the colleague or number
  could ring twice. Everything is now saved before the provider is asked.
- On a queue call, a transfer or a join locks the queue entry before the browser call,
  in the same order as the queue's webhooks; the other order could make the transfer
  fail after the caller had already been moved.

### Upgrading to 20.0.2.87.0

No migration and nothing to do after the upgrade.

- The job that reads unfinished call statuses stops asking a provider that does not
  answer after its first failure, instead of waiting out a timeout for each call, and
  saves each company's results before asking the next company.
- The missed-call notice waits at most five seconds for a call another request is
  updating; after that the notice is skipped (logged) rather than the caller kept
  waiting.

### Upgrading to 20.0.2.88.0

No migration and nothing to do after the upgrade.

- An agent call that had no relay secret (logged since the upgrade to 20.0.2.73.0 by a
  route that could not give it one) answered the relay with a server error instead of
  "This relay session is not for this call."

### Upgrading to 20.0.2.89.0

No migration and nothing to do after the upgrade.

- **Route Browser Calls to Odoo** stopped with "The provider does not know this
  resource" when the TwiML App had gone from the account (after a provider switch, say);
  it now creates a new one. A new app whose SID Odoo cannot keep is removed at the
  provider at once, with "The provider answered a TwiML App SID Odoo cannot use: …",
  instead of being left behind on every press.

### Upgrading to 20.0.2.90.0

No migration and nothing to do after the upgrade.

- The queue clean-up took each company's oldest live entries, calls in progress
  included: enough long calls kept a caller whose wait had run out from reaching the
  fallback. Callers still waiting or ringing now come first.

### Upgrading to 20.0.2.91.0

No migration and nothing to do after the upgrade.

- **Sync Account** and **Get Balance** checked only that the user was a VoiceML
  administrator. They now need a system administrator who belongs to that company, as
  the settings page already did; a call from outside the settings is refused the same
  way.
- Changing **Voice Provider** without entering the new account's SID or key is refused:
  the old provider's credentials would have been sent to the new provider's host by the
  next request.

### Upgrading to 20.0.2.92.0

No migration script. The release also changes the relay: redeploy it with Odoo.

- An inbound MMS whose media the provider answered with 401 or 403 was retried for good
  on this branch (the 19.0 fix of 2026-12-22 had not been carried over): those answers
  are now permanent misses, as 400, 404 and 410 are. The text is kept without that
  medium.
- The relay: a start whose answer was lost after it was sent releases the lease Odoo may
  have granted; a superseded socket is closed with code 1000; checkpoints stay within
  Odoo's limit; an interrupt during the last piece cuts that reply; and deeply nested
  JSON and malformed restored history are handled.

### Upgrading to 20.0.2.93.0

No migration script; the upgrade replaces a database constraint by itself.

- A number's SID was unique across all companies. A provider keeps a number's SID when
  it moves between accounts, so the new owner's **Sync Account** failed with "This
  number is already synced." until the old owner synced. It is now unique within a
  company.

### Upgrading to 20.0.2.94.0

No migration script.

- Since 20.0.2.74.0 the webhook works in the company's spoken language, and the notes
  and notices it wrote followed it: a user whose language is Spanish got the missed-call
  and voicemail notices in the company's French. The call summary on a contact, the
  missed-call notice and the voicemail notice are now in the language of the contact or
  user they are for. A language deactivated since it was chosen falls back to English.

### Upgrading to 20.0.2.95.0

No migration. The connector's manifest stays at 20.0.2.94.0; this is a relay-only
release. Redeploy the relay.

- Reconnect start answers can arrive out of order: a lower reconnect attempt no longer
  supersedes a higher one, and a superseded socket still offers its checkpoint and
  result to Odoo, which decides by lease. Before, a reconnect could leave no transcript
  and hold the call until the lease expired.

### Upgrading to 20.0.2.96.0

No migration script.

- With VoiceTel, an AI agent's **TTS Provider** and **Transcription Provider** are now
  shown and sent, as with Twilio: the platform honours them per call. An agent with
  neither set keeps the account's own providers. A provider needs the account's
  credentials for it, and Google speech the Cloud Text-to-Speech API enabled in the
  account's Google project; see [AI agents](configuration.md#agents).
- The agent's speech field is labelled **TTS Provider** (it read "Tts Provider").

### Upgrading to 20.0.2.97.0

No migration script.

- The bundled VoiceML RTC SDK is updated from 0.6.0 to 0.8.1, bringing the SDK's hold,
  registration and quality fixes. Users reload Odoo to fetch the new bundle.

### Upgrading to 20.0.2.98.0

No migration script.

- The bundled VoiceML RTC SDK is updated from 0.8.1 to 0.10.6. Holding or resuming a
  call while the platform is changing its media now waits for its turn instead of being
  refused. The SDK's new meeting, busy lamp, voicemail and presence features are not
  used by the phone. Users reload Odoo to fetch the new bundle.

### Upgrading to 20.0.2.99.0

No migration script, and no change to how the add-ons or the relay work: the
[Known limitations](limitations.md) page names the current versions again.
