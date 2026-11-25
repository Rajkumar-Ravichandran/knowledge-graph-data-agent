---
id: my_term                 # = filename stem
title: <Term> (<expansion>)
type: lexicon
last_verified: YYYY-MM-DD
related: []                 # the node(s) the term maps to
term: <Term>                # the word as people write it
means: node_id_or_unavailable   # a node id, or `unavailable` when the warehouse cannot answer it
aliases: []                 # other spellings; the resolver matches these before metric aliases
---

## Meaning

How people use the word and which node it maps to. One term per node when the resolver
should act on it.

For a glossary (many terms, read by people and agents but not acted on by the resolver), set
`term` and `means` to something nobody types, leave `aliases` empty, and put the terms in a
table. See `acme-glossary` and `acronym-collisions`.

## Disambiguation

If the word has more than one meaning, list each meaning, the cue that selects it, and what
to ask when there is no cue.
