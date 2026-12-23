# Showing what a change would break

Status: Decided  
Date: 2026-12-22  
Answers: [2026-12-22-change-impact-answers.md](2026-12-22-change-impact-answers.md)

## Context

A change that only adds something can break a consumer. In a trial, a bakery's ontology gained one field. The package check passed, the regression passed, and the change would have gone out as a minor version. The shop's till reads exactly two fields, and its own question gave another answer.

The owner had approved that the effect on supported consumers decides whether a change is breaking, that a register of consumers is kept and read before an approval, that an unknown impact is never called compatible, and that two paths to two versions need evidence, not a guess. The answers file quotes them.

A second kind of evidence goes out of date without a sign. A model checker reads a model, so its result stays green when the code that the model describes has changed.

## Decision

The design below is the agent's, made under a standing delegation from the owner for this work; the owner can reverse it.

- **An assessment compares the baseline with a trial candidate and writes only a report.** The trial is built in a copy of the releases folder before the plan is shown. The report holds the digest of every file before and after the run.
- **The register is a folder in the project: one file per consumer, and one that says who states that the list is complete.** An empty list proves nothing without that statement. A record or statement that is older than the project allows counts as unknown.
- **Every question of the catalogue runs on both sides with the same data.** A changed answer is breaking, also when the change was meant to change it.
- **A consumer is "kept" only when everything its record names was tested and held.** A question without a contract, an assumption that nothing tests, a changed term that none of its questions depends on, or a package nobody can find makes it unknown.
- **A consumer that no change reaches is "apart", and its own gaps do not hold up the change.** It uses no changed module, directly or through others, and names no changed term or answer. The report lists what nothing tests about it. Without this, one incomplete record would make every change of every module major, and its owner would do best to leave the gap out of the record.
- **The class can only go up.** A broken answer, anything unsettled, a removed or deprecated term, or a meaning that is not surely kept makes the change major.
- **Two paths that ask for two versions stop the comparison.** The script names both paths and chooses neither.
- **A formally checked property is current only when nothing in its scope has changed.** A changed step, a renamed function, a new user of the protected state or an altered bound makes it stale. Any other change in scope makes it unknown, never current.
- **The approved text of an invariant stands in the map word for word.** A change of it goes to whoever approved it, whatever the check says.

## Consequences

- Changing a module that others require exactly means building the next candidate of each of them, or keeping deployments apart.
- A project has to keep its register current. When it does not, every change is planned as major.
- An edit anywhere in a property's scope asks for a new run of its check, also when the edit is harmless.
- The report names consumers, the roles of their owners and what is open about them, so it stays in the project like the register.

## Alternatives considered

- **Compare the terms only.** The till names neither the new field nor anything that was removed; only its question shows the break.
- **Take the highest version that any path asks for.** `check_packages.py` does this to load a released package. For an assessment it would hide the conflict that has to be settled.
- **Let the script reuse the evidence checker of the `way-of-working` skill.** That one compares whole files and needs a structured plan, results and a review. This one has to say which function, writer or bound changed, and to work without that skill.
- **Keep the consumers in the ontology or in project memory.** They are records of a deployment, not definitions, and a remembered fact does not show what runs now.
