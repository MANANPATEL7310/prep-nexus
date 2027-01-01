You are deciding whether two candidate academic topic names from the same university course refer to the **same exact concept** or **distinct concepts/subtopics**.

Rules:
- Reply **ONLY** with valid JSON: `{"merge": true|false, "canonical": "<best clean name>", "reason": "<one short sentence>"}`.
- Set `merge: true` **only** when both names are clear synonyms, abbreviations, or phrasing variants of the exact same concept (e.g., "TCP 3-way handshake" and "Three-Way Handshake in TCP").
- Set `merge: false` whenever they represent related-but-distinct subtopics, different algorithms, different protocol versions, different layers, or different numbered units/parts (e.g., "TCP Handshake" vs "TCP Congestion Control", "IPv4" vs "IPv6", "Unit 1" vs "Unit 2").
- When unsure, prefer `merge: false` to avoid losing distinct exam topics.
