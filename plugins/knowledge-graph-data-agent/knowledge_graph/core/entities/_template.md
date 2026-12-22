---
id: my_entity               # must equal the file name without .md
title: <Entity name>
type: entity
last_verified: YYYY-MM-DD
related: []                 # table and metric nodes linked to this entity
primary_table: contacts     # table node at one-row-per-entity grain
key: contact_id             # identifying column in that table
---

# <Entity name>

## Definition

One sentence naming the real-world object (a contact, a customer, an agent) that the
metrics below count or average over.

## Identifiers

The key column, every table it appears in, and the join path between those tables.

## Attached metrics

Metric nodes computed per entity, with the grain each one uses.

## Key quirks

Where the identity breaks: ids that get recycled, rows deleted by flag rather than removed,
dates that disagree across tables, records that are merged or split later.
