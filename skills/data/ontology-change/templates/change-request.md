# Change request for a released ontology

Copy this file for each request and keep the filled copy outside the released packages. The requester fills part 1; the role that may let the work start fills part 2, the go-ahead; the agent fills part 3 as it works. The release itself is approved later, once its candidate has passed the checks and the store-load rehearsal, and that approval is recorded in part 3. Name people by role, not by name. Leave a field blank rather than guess; write "none" when there is nothing to say.

## 1. The request (the requester fills this part)

- **Title:** one line that says what changes.
- **Requester role:** the role asking for the change, such as "data steward for the module".
- **Kind of change:** one or more of: add a term; change a label, a definition or a scope note; move a term in the hierarchy; add or change a relationship or property; add or change a shape; add or change a mapping to another vocabulary; deprecate a term; add a module (its first release belongs to the ontology skill); other (say what).
- **Released version this request starts from:** the release, or each module and its version, as the catalog lists them.
- **Terms affected:** each term's IRI, or its label and module when the IRI is not known. For a new term, the proposed label and the module that will own it.
- **What changes:** for each term, what the release says now and what it should say. Quote the released text.
- **Why:** the need. Name the competency question or the requirement the change serves, or say that none does yet.
- **Evidence:** each source, with its evidence tier, its date or version, and the passage that supports the change.
- **Who and what uses the affected terms, as far as you know:** reports, queries, systems, stores and other modules.
- **Wanted by:** a date or a release, if there is one.

## 2. Go-ahead (the role that lets the work start fills this part)

- **Role giving the go-ahead:** the role that may let work on this request start.
- **Go-ahead:** that role's own sentence that work on this request may start, quoted exactly, with the date. It does not approve the release.

## 3. Record of the change (the agent fills this part)

- **Classification:** major, minor or patch for each change, with the answer to the meaning-change test.
- **Next versions:** each affected module and its next version.
- **New module:** if the request adds a module that new-module.md, "Decide whether it is a new module", finds is new, write "handed to the ontology skill" and the date; the rest of the request stays here. Otherwise "none".
- **Terms affected:** each affected term's IRI, new IRIs included.
- **Shapes affected:** each shape that constrains an affected term, and what the change does to it.
- **Mappings affected:** each mapping to another vocabulary that names an affected term.
- **Modules that pin an affected module:** each module whose manifest lists one under `depends_on`, with the version it pins.
- **Competency questions affected:** each question, its registered query files, and what the change does to it.
- **Impact report:** the path of the report of `scripts/impact.py`, its verdict, each consumer that breaks or is unknown, and what was agreed with its owner.
- **Stores and viewers to update:** each store or viewer that holds the release.
- **Store-load rehearsal:** for each store, the record release.md, "Schedule the store-load rehearsal", asks for, or why there is none.
- **Plan accepted:** the person's words and the date.
- **Release approved:** the role that approves this release (release.md, rule 6); its sentence, quoted exactly, with the date; the answers file that saves it; the test that reads it from there; and the commit `build_package.py tag` tagged (with no git, the manifest).
