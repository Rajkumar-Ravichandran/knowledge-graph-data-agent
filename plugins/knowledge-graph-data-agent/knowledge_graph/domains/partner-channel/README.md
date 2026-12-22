# Domain: partner channel

## What this domain covers

Customers who come to Acme through sales partners: resellers and implementation consultants
who buy or manage Acme accounts on behalf of their clients. The partner team wants to know
whether these customers need different support and whether partners themselves contact
support on their clients' behalf.

## Route here when

- The question mentions resellers, referral partners, implementation partners, "partner-
  sourced" or "partner-managed" accounts.

## Do not route here when

- "Partner" means an outsourcing vendor (`partner_a`, `partner_b`): cues are "agents",
  "vendor", "BPO", "outsourced". Route to the vendor nodes. See `acronym-collisions`.

## Data availability

**Not in the demo warehouse.** There is no flag for partner-sourced accounts and no way to
tell whether a contact came from the customer or from their partner. Answer "not available"
and point to `partner-channel-proxy-policy` for what not to substitute.

## Nodes

| Node | Type | Use it for |
|---|---|---|
| `partner-channel-overview` | business-context | Who the sales partners are and what the team wants to know |
| `partner-channel-proxy-policy` | analytical | Why vendor, plan or region must not stand in for partner-sourced |

## Related core nodes

`acquisition-partner-referral`, `acronym-collisions`, `customer`, `outsourced`.
