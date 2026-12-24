# Two open models point at possible exceptions

Status: Decided  
Date: 2026-12-24  
Answers: [2026-12-24-exception-finder-answers.md](2026-12-24-exception-finder-answers.md)

## Context

A rule without its exception is wrong. The word rules of `extract.py` find only the wordings they list. In a test with three sets of made-up policies they found 25 of 101 exceptions.

## Decision

On 23 December 2026 the owner said which tools to use:

> we should be using  Our open source tools for this..

The owner then set the rule for choosing among them:

> Also for these exceptions, should we just use the best tool for the job? It doesn't have to be spacey, it's whatever tools give us the best coverage for these exceptions.

The same day the owner added a condition for every tool:

> by the way whatever tools we pick must run on Windows.

The design below is the agent's, made under a standing delegation from the owner for this work; the owner can reverse it.

- **GLiNER2 and Nemotron 3.5 Decision 8B mark sentences, and one mark is enough.** Together they missed the fewest exceptions. The order for choosing was fixed before the first run: fewest critical exceptions missed, then fewest missed, then fewest false alarms.
- **The report lists every sentence.** No tool found every exception, so an unmarked sentence is shown too, and the program has no exit code for "finished".
- **A tool that gives no usable answer is named at the sentence.** The sentence never counts as unmarked.
- **Nothing leaves the computer.** GLiNER2 is loaded from a folder with fetching switched off. The decision model is asked at an address of this computer; any other address is refused, and no proxy or redirect is followed.
- **What is restricted reaches no model.** The code that keeps it from `extract.py` decides here too, also for the heading and the sentence that go along as context.
- **Both models are optional,** and the program starts no server and fetches no model.

## The test

An agent that took no other part in the work wrote three sets of policies with a key. A digest fixed each key before the first run. The sentences were given to each tool one by one.

| Tool | Critical missed, of 54 | Missed, of 101 | Marks on no exception, of all marks |
|---|---:|---:|---:|
| GLiNER2 and Nemotron, limit 0.7 | 1 | 2 | 104 of 203 |
| GLiNER2 and Nemotron, limit 0.3 | 0 | 1 | 133 of 233 |
| Nemotron alone, limit 0.3 | 2 | 10 | 61 of 152 |
| GLiNER2 alone | 3 | 6 | 94 of 189 |
| Gemini Decision 2, a hosted model, limit 0.5 | 3 | 17 | 20 of 104 |
| Word rules | 40 | 76 | 0 of 25 |

Read this table with care:

- The pair with the limit 0.7 was named before the third set existed. It then missed one critical exception there. The bar was to miss none, so it was not met.
- The limit 0.3 was chosen after all three sets had been seen. Its result is therefore too good to rely on.
- Made-up policies are tidier than real ones.

## Consequences

- A person still reads the whole document. The marks say where to begin.
- About half of the marks are wrong. How long a person needs for them is not measured.
- Without a graphics card the decision model is slow: about 17 seconds for a sentence on a small Windows computer, against half a second for GLiNER2.
- Before company use, somebody has to read NVIDIA's own licence of the decision model.

## Alternatives considered

- **Adding the hosted model to the pair.** It found nothing more, and the text would leave the computer.
- **One model alone.** Each missed more.
- **A higher limit.** It gives fewer false alarms and misses more. A missed exception costs more than a sentence read in vain.
