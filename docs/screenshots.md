# Screenshots

For anyone seeing what the connector looks like before installing. Before: the
[documentation index](README.md). Next: [Installation](installation.md) or
[Getting started](getting-started.md).

What the connector looks like in Odoo 20.0 Community. The company, the people and the
calls are fictional, the numbers are from the 555-0100 to 555-0199 range kept for
fiction, and the calls in the browser phone are simulated. The pictures are taken by
[a script](../scripts/README.md#taking-the-screenshots-again), so they can be taken
again when the interface changes.

- [A call comes in](#a-call-comes-in)
- [The browser phone](#the-browser-phone)
- [Calls, contacts and leads](#calls-contacts-and-leads)
- [AI voice agents](#ai-voice-agents)
- [Routing and settings](#routing-and-settings)

## A call comes in

The browser phone rings on any page of Odoo and names the caller when one contact has
the number.

![The browser phone ringing over a contact's page, with the caller's name and the Answer and Reject buttons](images/incoming-call.png)

## The browser phone

|                                                                                   On a call                                                                                   |                                                         Dialing by name                                                         |                                                       Recent calls                                                        |
| :---------------------------------------------------------------------------------------------------------------------------------------------------------------------------: | :-----------------------------------------------------------------------------------------------------------------------------: | :-----------------------------------------------------------------------------------------------------------------------: |
| <img src="images/phone-active-call.png" width="270" alt="The phone during a call: the caller, the time, the keypad, and buttons to hang up, mute, hold, transfer and record"> | <img src="images/phone-keypad.png" width="270" alt="The keypad with a name typed: a colleague who is on a call, and a contact"> | <img src="images/phone-recent.png" width="270" alt="Recent calls by day, with answered and missed calls and a voicemail"> |

|                                                               Queues                                                                |                                                Conversations                                                 |                                         A conversation                                         |                                                             Planned calls                                                              |
| :---------------------------------------------------------------------------------------------------------------------------------: | :----------------------------------------------------------------------------------------------------------: | :--------------------------------------------------------------------------------------------: | :------------------------------------------------------------------------------------------------------------------------------------: |
| <img src="images/phone-queues.png" width="200" alt="Two callers waiting in the Customer Support queue, each with a Pick up button"> | <img src="images/phone-messages.png" width="200" alt="The list of text conversations, with unread messages"> | <img src="images/phone-conversation.png" width="200" alt="A text conversation with a contact"> | <img src="images/phone-activities.png" width="200" alt="Call activities due today, with buttons to call, reschedule and mark as done"> |

What each button does is in the [user guide](user-guide.md).

## Calls, contacts and leads

Every call is in the call log, with the contact, the user and the outcome.

![The call log: inbound, outbound and internal calls with their contact, user, status and duration](images/call-log.png)

Calls and texts are also on the contact, among its other messages.

![A contact whose messages include texts and logged calls](images/contact.png)

With `voiceml_crm`, a lead shows its calls and the summary of the latest recorded one.

![A CRM opportunity with a VoiceML Calls button and a tab with the summary of the latest recorded call](images/crm-lead.png)

## AI voice agents

An agent has a greeting, instructions, the tools it may use and the people it may
transfer to.

![The form of an AI voice agent: greeting, system prompt, enabled tools, handoff targets and limits](images/ai-agent.png)

Its calls are logged with the transcript and a summary.

![A call answered by an AI voice agent, with the outcome, the transcript and the summary](images/ai-agent-call.png)

## Routing and settings

A number rings a user or a group, or goes to an app, an agent, a menu or a queue.

![The numbers list, with the ring group and menu shown among the routing columns](images/numbers-list.png)

![The routing of a number that rings a group of three users](images/number-routing.png)

A number can answer within its business hours, timezone and weekly schedule.

![The Business Hours section of a number: Answer Within Hours, timezone, when closed, the message, the weekly schedule and the holidays](images/number-hours.png)

A spoken menu sends the caller on by the key they press.

![A menu with its greeting and four options](images/menu.png)

Desk phones and softphones sign in with the extensions managed in Odoo.

![The list of SIP extensions with their users](images/sip-extensions.png)

A SIP domain says which devices may register and call, and can route its calls to Odoo.

![The form of a SIP domain: devices, who is let in, calls into the domain, recording and other settings](images/sip-domain.png)

Each company has its own account, browser phone, voicemail, SMS and AI settings.

![The VoiceML settings: the provider's account and the browser phone](images/settings.png)

How to set these up is in the [configuration guide](configuration.md).
