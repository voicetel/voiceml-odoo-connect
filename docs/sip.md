# SIP

For the VoiceML administrator managing SIP from Odoo, and the integrator using SIP
domains and extensions. Before: [Configuration](configuration.md). Next:
[Provider profiles](provider-profiles.md) or [Known limitations](limitations.md).

**VoiceML › Configuration › SIP** shows the account's SIP configuration and changes it
from Odoo. It is for VoiceML administrators.

The browser phone needs none of this: it signs in with an access token, and no SIP
password is ever sent to it. An administrator sees a SIP password in the browser only
once, when New Credential or New Password shows it. See
[Browser phone](browser-phone.md).

SIP management is covered by automated tests with a simulated provider and has also been
verified against a live VoiceTel account.

## How it stays in step with the provider

The provider is the source of truth, and Odoo a remote control for it.

- **Load SIP Configuration** (also **Load From Provider** above each list) reads the
  whole configuration of the current company's account. What is new there appears, what
  changed there changes here, and what was deleted there disappears here. It sends
  nothing. If a kind of resource cannot be read, Odoo keeps what it has of that kind; if
  the account cannot be reached at all, nothing is changed in Odoo.
- **A change made in Odoo is made at the provider at once,** when you save. If the
  provider refuses it, you see its message and Odoo keeps the old values. Deleting a
  record in Odoo deletes the resource at the provider.
- Changing several records together is several requests. If one is refused after others
  were accepted, Odoo says how many were made: load again to see them.
- What the provider has is shown as it is, even when Odoo would not accept it in a form.

- **By itself:** in the settings, **SIP Configuration** loads it every hour or every
  day. It is off at first. **Sync Account** loads it too.
- **Sync Report** says for each kind of resource when it was last loaded, what that
  changed, and what went wrong. A kind that cannot be loaded keeps what Odoo has of it
  and does not stop the others.
- What a load removes here takes along what only Odoo knew of it: the user of an
  extension is forgotten with the extension.

Two companies never see each other's configuration, and each account belongs to one
company.

## Extensions

**VoiceML › Configuration › SIP › Extensions** is where a user gets a desk phone or a
softphone. An extension is a credential that devices register with: every credential of
a list that a domain accepts for registration is shown here, also one made elsewhere.

![The list of SIP extensions with their users](images/sip-extensions.png)

**New Extension** asks for the extension, the user, the domain and the **Credential
List** that keeps the extension, and does the rest. The list is one the domain accepts
for registration, by default one whose devices may also call. It makes the password and
shows it once with the domain: enter both in the phone. If no list is chosen, for
example because the domain accepts none for registration yet, it makes one and lets it
register and call.

- An extension of digits has at most six: a longer one can be taken for a phone number.
- **User** says whose phone it is. It is kept in Odoo only, and a load leaves it alone.
  The user's extensions are shown on the user's form.
- **New Password** signs the phones out until they have the new one. Deleting an
  extension deletes its credential.
- **Activation Code** (VoiceTel only) asks the provider for a single-use code for the
  extension's domain and shows it once with its expiry and the domain. In the phone or
  app, choose to set up with an activation code and enter the code and the domain; the
  device configures its own SIP settings. A code works once, for one device, until the
  expiry the provider returns (shown with the code): if it is used, expired or lost, ask
  for a new one. Odoo does not keep it. Twilio has no such API, so the button is not
  shown there.

With VoiceTel the list also says whether a device is **Registered** now, what it calls
itself and when it last registered. That is read when the page is opened and with
**Refresh**; only the latest is kept. Twilio does not say it, and the columns are not
shown.

An extension can be called from the browser panel, with VoiceTel and with Twilio. A
user's preferred extension also rings with their browser and phone. **Route Calls to
Odoo** on a domain sets its Voice URL and status callback to signed Odoo URLs. An
extension with an assigned user can then place calls through Odoo; the outbound call is
logged with that user and the destination contact.

The domain is the one the provider says the call arrived on (`SipDomainSid`), not the
host in the caller's `From`, which the device writes. Of `From` Odoo reads only the
user, and it must name one extension of that domain's credential lists for calls.
Refused are unknown and unassigned callers, a call that names no domain of the company,
a user name found in two of the domain's lists, and a caller Odoo cannot be sure of:

- Any call into a domain that has an IP access list for calls, with either provider: the
  provider lets a device whose address is in the list in without a password, whatever
  extension it names. Odoo asks the provider at each call, not its own copy, which may
  be older, and refuses the call when the provider cannot answer. Without such a list,
  the provider has authenticated the caller with the credential of the extension it
  names.
- Any call into a domain that an IP record sends calls to (see [Trunking](#trunking)):
  the calls of that address reach the domain whatever extension they name. Odoo reads
  the account's IP records at each call, likewise.
- With VoiceTel, also an extension that is not registered (as last refreshed on the
  **Extensions** page).

Odoo trusts the extension that the user part of `From` names among the devices the
provider let in. VoiceTel checks a device's password on a call into a domain, but not
that `From` names the same extension. So on VoiceTel, any device authenticated on a
domain can call through Odoo as any extension of that domain, with that extension's user
and caller ID. Give **Route Calls to Odoo** only to domains whose devices you trust
alike.

## Domains

A domain is where SIP devices sign in and where SIP calls arrive.

| Field                                                 | Meaning                                                                                                                                                                                                                     |
| ----------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **Domain**                                            | The host name, such as `example.vml.voice.tel` with VoiceTel or `example.sip.twilio.com` with Twilio. It cannot be changed later: create another domain.                                                                    |
| **Description**                                       | A label for the domain                                                                                                                                                                                                      |
| **Devices Register**                                  | Phones and softphones may sign in to the domain                                                                                                                                                                             |
| **Require Encryption**                                | Accept TLS and SRTP only                                                                                                                                                                                                    |
| **Transfers**, **Transfer Caller ID**                 | Whether the domain's devices may transfer a call, where to, and which number the third party sees. VoiceTel only                                                                                                            |
| **Voice URL**, **Fallback URL**                       | Where a call into the domain is answered with TwiML, with **Voice Method** and **Fallback Method** (`POST` or `GET`)                                                                                                        |
| **Status URL**                                        | Told when such a call ends, with **Status Method**                                                                                                                                                                          |
| **Emergency Calls**                                   | Allow emergency calls, presenting the number whose SID is in **Emergency Caller SID**. Check the rules that apply where the devices are, and the address of the number, before relying on it                                |
| **Record Device Calls**, **Silence at Start and End** | Whether the provider records the calls that the domain's devices place. VoiceTel only. These calls do not pass through Odoo: the company's recording settings do not apply to them, and the recordings stay at the provider |
| **BYOC Trunk**                                        | The trunk of your own carrier for the domain, see [BYOC](#your-own-carrier-byoc)                                                                                                                                            |

### Who is let in

Three choices on the domain, each a set of lists:

| Field                                 | Effect                                                                                                          |
| ------------------------------------- | --------------------------------------------------------------------------------------------------------------- |
| **Credential Lists for Registration** | Devices sign in with a credential of these lists. It lets calls ring them; on its own it does not let them call |
| **Credential Lists for Calls**        | A call into the domain is let in with a credential of these lists. A device needs it to place calls             |
| **IP Access Lists for Calls**         | A call from one of these addresses is let in without a password                                                 |

A phone that both rings and calls has its list in the first two. The form warns when
devices may register but no list is chosen, when lists are chosen but registration is
off, and when a list's devices can be rung but not call. A domain that accepts nothing
for calls refuses them all.

Both providers keep two sets of lists for calls: the domain's own mappings and its
**Auth › Calls** ones, which the providers' consoles use. Either lets calls in. Odoo
shows the lists of both, adds a list to the domain's own, and takes a list away from
both.

Deleting a domain signs its devices out for good.

## Credential lists

A credential is a user name and password that a device signs in or calls with.
Credentials are kept in lists, and a list is what a domain accepts.

- **New Credential** on a list asks for the user name. Odoo makes the password, gives it
  to the provider and shows it **once**, with a button to copy it. It is not stored in
  Odoo and the provider does not return it. If it is lost, use **New Password**: the
  phones that use the credential are signed out until they have the new one.
- A user name has 1 to 32 letters, digits or any of `. _ ~ ! $ & ' ( ) * + = , -`, does
  not start with `+` (routing would take it for a phone number), and cannot be changed.
  Create another credential. A user name made at the provider with other characters
  still loads.
- **With VoiceTel the name of a list can be its caller ID.** When the name is a phone
  number, the list's devices present that number when they call. The form says so, and
  warns when the number is not one of the company's validated caller IDs. Any other name
  is only a name.
- Deleting a list deletes its credentials.

## IP access lists

A list of addresses that may call into a domain without a password, for a PBX or a
session border controller with a fixed address. Each entry has a description, an address
and a **Prefix Length**: 32 is that one address, 24 its whole `/24` network. A prefix
length of 0, which would let everyone in, is refused. Deleting a list deletes its
addresses. An address made at the provider without a description is loaded with the
address as its description.

## Trunking

VoiceTel and Twilio have two ways to take the calls of a PBX or a session border
controller with a fixed address:

- **An IP access list** mapped for calls on the domain. The PBX calls the domain by its
  name, and its address is its password. This is the usual way.
- **An IP record** with a domain. Calls from the address go to that domain, whatever
  name the PBX calls. An address belongs to one account only, so the provider checks who
  owns it.

**SIP › IP Records** shows the account's IP records and says which domain takes the
calls of each. An address and its prefix length cannot be changed. The provider assigns
addresses to an account itself: it refuses a new record for an address it has not
assigned to the account, and Odoo says so. With VoiceTel, ask VoiceTel support to assign
it, then load the configuration and choose the domain.

## Your own carrier (BYOC)

- **SIP › Connection Policies:** where calls to your carrier are sent. Each target is a
  SIP address such as `sip:gw.example.com`. The lowest **Priority** is tried first, and
  **Weight** shares the calls among targets of one priority. A target can be switched
  off without deleting it.
- **SIP › BYOC Trunks:** a trunk has a connection policy for the calls to the carrier,
  and a Voice URL that answers the calls from it. **Look Up Caller Names** may cost
  extra for each call.

A policy or a domain that a trunk uses cannot be deleted. Odoo's own calls do not go out
over a trunk; the trunk serves the applications and domains that name it.
