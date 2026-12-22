---
id: vendor-model
title: How support staffing is split across vendors
type: business-context
last_verified: 2026-11-24
related: [vendor, outsourced, agents, vendor-inhouse, vendor-partner-a, vendor-partner-b, support-model]
---

## Context

Acme Support (a fictional company) staffs its queues with an in-house team and two
outsourcing partners. The 2025 roster has 63 in-house agents (52%), 18 at `partner_a` (15%)
and 39 at `partner_b` (33%). Contact shares follow the roster: about 52%, 15% and 33% of
non-test contacts. (The partner contracts were sized at 30% and 20%; actual hiring landed
differently, so use the roster, not the contract, for shares.)

Contacts are routed to whichever agent is free, so every vendor sees the same topic and
channel mix in expectation. A vendor-level gap that persists after controlling for topic is
therefore a real performance difference.

## Why it matters for analysis

- `partner_b` runs about five points below the others on FCR all year, and fell much
  further in chat for two weeks in August 2025. Keep the structural gap and the incident
  apart (`partner-b-structural-fcr-gap`, `partner-b-chat-fcr-drop`).
- `partner_a` is small: its monthly survey metrics carry about 180 responses.

## Source

`src-generator`, `src-vendor-contracts`.
