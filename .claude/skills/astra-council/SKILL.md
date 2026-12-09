---
name: astra-council
description: Fast two-model thinking workflow (User, Neon, Astra) for natural-language brainstorming, difficult math/research/architecture questions, and deep diagnosis when no workers or independent implementation review are needed. (Slash command /astra already inlines this workflow; do not re-invoke this skill when /astra is active.)
---

# Astra Council

1. **Anti-Anchoring Brief & Mode Selection**: Distill the user's request and relevant context into a focused `<400`-word brief for `astra-architect`:
   - Start with `READ-ONLY CONSULTATION — review and diagnosis only, no edits.` and an explicit mode line:
     - `MODE: ARCHITECTURE` for open design, architecture trade-offs, research ideation / experimental design, and first-principles vs. pragmatic options.
     - `MODE: DIAGNOSIS` for root-cause debugging, deep technical Q&A, or escalations.
     - `MODE: CRITIQUE` for a decoupled defect audit or red-team review of an existing proposal, research idea, experimental design, plan, or diff (ask Astra to list concrete defects anchored to `file:line`/prior work/confounders and classify `fatal` vs. `fixable` rather than rewriting a draft to satisfy critics; never run multi-round AI-review→AI-revise loops without human evidence checks).
   - Separate **Fixed Constraints** (non-negotiable requirements, established repo conventions, and `"must not be..."` anti-specs ruling out lazy outcomes) from **Open Choices** (where Astra should explore divergent alternatives).
   - Pass repo-relative `path:Lstart-Lend` pointers to the exact source files or configs producing the symptom or defining the boundary instead of pasting large files or secondary summaries.
   - Omit Neon's own hypothesis or preferred recommendation on initial consults so Astra forms an independent judgment without anchoring.
   - Frame the brief around concrete invariants, questions, and evidence — avoid reviewer-anxiety wording (such as asking Astra to anticipate every critic's objection) or `"scientifically airtight"` framing, which triggers defensive claim-softening and redundant filler in GPT-6.x Astra.
   - On high-stakes or multi-turn consults, append a compact one-line reminder to counter GPT-6.2 multi-turn steerability decay: `Commit to one judgment; report only concrete evidence-backed mechanisms and real unread/unverified gaps; omit negative scope disclaimers.`
2. **Fresh-Eyes vs. Follow-Up**: Invoke `astra-architect` once. Start a fresh session for independent critiques, diagnoses, or escalations; reuse an existing Astra session only for same-topic follow-ups without mutating prior turns. If a material requirement is missing, clarify with the user first rather than making a second speculative call.
3. **Neon Translation**: Translate Astra's response into natural prose with these four sections:
   - **核心结论（说人话版）**
   - **Astra 的高价值洞见 / 突破点**
   - **Neon 补充视角** — strip any residual defensive filler (negative scope disclaimers, unrequested contrasts, or ungrounded prerequisites) during translation while preserving every genuine unread/missing file, unverified gap, or failed check Astra surfaced; check Option A against both **modal boilerplate drift** (generic template dressed up as first-principles) and **over-theorizing / ungrounded novelty** (violating fixed constraints or adding abstraction where existing repo conventions win), and note any ignored engineering experience.
   - **下一步建议** — state whether a small task fits `/worker`, deep literature reading or batch synthesis fits `/smarter`, standalone read-only verification fits `/reviewer`, a clear implementation needs `/fast-delegate`, the design justifies `/commlaude`, or no further workflow is needed.
4. Preserve exact formulas, proofs, and code when precision matters. Show longer raw Astra excerpts only when the user asks.

Do not create worker tasks or modify production files in this workflow.
