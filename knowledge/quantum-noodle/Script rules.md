---
tags: [quantum-noodle, script, writing]
status: proposed
created: 2027-01-02
author: agent
---
# Script rules

How to write a script that sounds human and passes platform scrutiny.

## Humanizer pass

Run every script through a humanizer that removes AI-writing patterns. The list
below is adapted from Wikipedia's "Signs of AI writing" guidance and platform
best practices.

### Words and phrases to remove or replace

| Avoid | Why |
|-------|-----|
| delve, delves, delving | overused by language models |
| it's not just X, it's Y | cliché structure |
| testament (as in "a testament to") | pompous filler |
| pivotal | overused in AI prose |
| unleash, unlock | marketing-speak |
| game-changer | cliché |
| utilize | use "use" |
| facilitate | use "help" or "let" |
| leverage (verb) | jargon |
| myriad | often sounds pretentious |
| plethora | same |
| realm | vague |
| tapestry | metaphor overload |
| landscape (non-literal) | same |

### Patterns to avoid

1. **Rule-of-three padding** — "speed, power, and precision" when one word would do.
   Cut to one or two.
2. **Em-dash overuse** — one per script is plenty; rewrite as a comma or new sentence.
3. **Introductory adverbs** — "Interestingly," "Remarkably," "Surprisingly," —
   often filler. Cut them.
4. **Passive voice pileup** — prefer active voice unless the actor is unknown.
5. **Rhetorical questions that answer themselves** — "What makes this possible?
   The answer is simple." Just state the answer.

### Tone

- Conversational, not academic. Imagine explaining to a smart friend.
- Short sentences. Average 12-15 words.
- Contractions are fine: "it's," "don't," "won't."
- First person sparingly: "let's look at" is okay; avoid "I believe."

## Script JSON structure

A script is `script.json` with an array of beats:

```json
{
  "title": "Event Horizon",
  "duration_target_s": 55,
  "beats": [
    {
      "narration": "What actually happens when you cross a black hole's event horizon?",
      "equation": null,
      "visual": { "type": "manim", "scene": "EventHorizonIntro" }
    },
    {
      "narration": "The boundary is defined by the Schwarzschild radius.",
      "equation": "r_s = \\frac{2GM}{c^2}",
      "visual": { "type": "manim", "scene": "SchwarzschildEquation" }
    }
  ]
}
```

`visual.type` is `manim`, `blender`, or `image` (a static PNG/JPG).

## Related

- [[Accuracy rules]]
- [[Shorts-first format]]
