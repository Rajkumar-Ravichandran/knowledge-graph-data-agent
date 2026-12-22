---
id: partner-channel-overview
title: The sales-partner channel
type: business-context
last_verified: 2026-11-24
related: [partner-channel-proxy-policy, acquisition-partner-referral, acronym-collisions, customer]
---

## Context

Two kinds of sales partner bring customers to Acme (all fictional):

- **Resellers** buy Acme seats and resell them with their own services. Their clients may
  never contact Acme directly.
- **Implementation consultants** set up Acme for new customers and often stay on as the
  customer's first line of support, contacting Acme on the customer's behalf.

The partner team's open questions: do partner-sourced customers contact support less (because
the partner absorbs it) or more (because setups are more complex)? Do partners need their
own queue?

## Why it matters for analysis

- None of these questions can be answered from the demo warehouse today; it needs an
  account-level partner flag and a contact-level "opened by partner" flag.
- The vocabulary clashes with the support vendors, which are also called partners
  internally. Every question with "partner" in it needs the check in `acronym-collisions`.

## Source

`src-partner-team` in `SOURCES.md`.
