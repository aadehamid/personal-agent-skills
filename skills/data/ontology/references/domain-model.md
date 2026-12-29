# Concept kinds, classes and properties

Serves Step 3. Read it before you decide what a term becomes (a SKOS concept, an OWL class, a property, a metadata property, a code-list value or a reference individual), and before you write a class or a property. The SKOS scheme itself is in `identity-taxonomy.md`, Step 3; the definition bar is in `quality.md`.

Standards: OWL 2 Web Ontology Language Primer (Second Edition), W3C Recommendation 11 December 2012, https://www.w3.org/TR/owl2-primer/; RDF Schema 1.1, W3C Recommendation 25 February 2014, https://www.w3.org/TR/rdf-schema/; SKOS Reference, W3C Recommendation 18 August 2009, §1.3 "SKOS, RDF and OWL", https://www.w3.org/TR/skos-reference/; SKOS Primer, W3C Working Group Note 18 August 2009, §5.2 "SKOS Concepts and OWL Classes", https://www.w3.org/TR/skos-primer/; SHACL, W3C Recommendation 20 July 2017, https://www.w3.org/TR/shacl/.

## Give every term one kind

1. **Record each term's kind in the identity table before you write it** (`templates/identity-table.md`). Take the first test that fits:

   | Kind | Test | Written as |
   |---|---|---|
   | **Code-list value** | It is one of the values a property takes from a governed list ("overdue", "lost"). | `skos:Concept` in the list's own scheme (`identity-taxonomy.md`, Step 3, rule 11) |
   | **Metadata property** | It records something about a term itself, not about the things the term describes (a graph name, a note for the people who maintain the ontology). | `owl:AnnotationProperty` (rules 5 and 8) |
   | **Property** | It names a link between two things ("a loan's borrower") or between a thing and a value ("a loan's due date"). When the link has an identity of its own, or facts of its own that the ontology must hold, such as an amount or a date, rule 10 decides. | `owl:ObjectProperty` or `owl:DatatypeProperty` (rules 5 to 8) |
   | **Class** | Consumers' records will be instances of it and a competency question or another requirement needs their properties or links ("which copy is this loan of?"), or rule 10 makes a link one, or it types a reference individual (rule 11). | `owl:Class` (rule 4) |
   | **Concept** | The business names and classifies it, and no question or other requirement needs the properties of its instances: an activity in a process hierarchy, a category, a kind used only to sort things. | `skos:Concept` in the main scheme (`identity-taxonomy.md`, Step 3) |
   | **Reference individual** | A named real thing, or a published rule or parameter in force (one organization, a lending rule, the 30 days that a published policy sets as its loan period). | An instance of a class, with a source and an as-of date (`foundations.md`, policy 2); a rule as rule 11 says |

   *Why:* SKOS concepts are OWL individuals and classes are classes; a system aware of the SKOS data model "will, however, need to appreciate the distinction" (SKOS Reference §1.3), and the SKOS Primer tells OWL DL users to keep the two "formally distinct" (§5.2). A class with `rdfs:subClassOf` makes a reasoner infer that a subclass's members are the parent's members; `skos:broader` between concepts infers no membership. Typing a naming hierarchy as classes claims memberships the business never stated; typing a record-bearing thing as a concept leaves its properties with no class to be the domain.
2. **When no test fits, or two do and neither rule 10 nor rule 11 settles it, put the term to the owner** with the evidence and a recommendation (`templates/decision-package.md`). *Why:* the kind decides which rules and checks apply, so a guess is a modelling decision.
3. **Give one IRI one kind.** When the business needs the same word as an activity in the hierarchy and as a class that records instantiate ("lending" the activity, "Loan" the record-bearing thing), mint two IRIs and link the class to the concept with an annotation property (`rdfs:seeAlso`; the SKOS Primer, §5.2, bridges them the same way with an annotation property of its own). *Why:* each kind keeps its own rules (one parent per concept; a domain and range per object or datatype property), and a reader never has to ask which meaning a triple uses.

## Classes

4. **Write each class as an `owl:Class` (never a bare `rdfs:Class`) with `rdfs:label` and `skos:definition` (tagged), a definition in the "thing" form of the quality bar (`quality.md`), and `rdfs:subClassOf` only where every member of the subclass is, by the domain's own rule, a member of the parent.** Declare disjointness only where the business guarantees it (`foundations.md`, conceptual modelling, rule 6). *Why:* a subclass axiom makes a reasoner infer membership, so an unearned one puts things in the wrong class without an error.

## Properties

5. **Give each property exactly one kind:** `owl:ObjectProperty` when the value is a thing with an IRI (a member, a copy, a code-list value), `owl:DatatypeProperty` when it is a literal (a date, an amount), and `owl:AnnotationProperty` only for metadata about terms rather than facts about the domain's things (a property-graph name such as `lpg:name`, a maintainers' note such as `lib:maintenanceNote`). Never a bare `rdf:Property` and never one IRI as two kinds. An annotation property needs a label and a definition (rule 8) but no domain or range: "Annotation information is not really part of the logical meaning of an ontology" (OWL 2 Primer, §8.1), and OWL 2 DL forbids one name as two property kinds (§8.3). Name it with a verb or a role noun read from the domain ("borrower", "loanOf", "dueDate"), in the direction you store (`promotion.md`, rule 8). *Why:* validation reads the kind and the range, and a property-graph load follows each value: an IRI value becomes a relationship and a literal a property, whatever the kind (the `ontology-to-lpg` skill, design rule 1). One kind and one range keep every value of a property the same sort.
6. **State one `rdfs:domain` and one `rdfs:range` per object or datatype property, and only where every use meets them;** an annotation property has neither (rule 5). RDF Schema 1.1 (§3.1, §3.2): where a property has more than one domain, "the resources denoted by subjects of triples with predicate P are instances of all the classes stated by the rdfs:domain properties". So two domains mean "both", not "either": where a property applies to two classes, give it a shared parent class as its domain, or make two properties. Use a concrete datatype as the range of a datatype property (`xsd:date`, `xsd:decimal`, `xsd:string`, `xsd:dateTimeStamp`), never `rdfs:Literal`; use `skos:Concept` as the range of a code-list property and name the scheme in its shape. *Why:* a domain and a range infer types; they never reject data, so a wrong one silently retypes things.
   When the selected reasoner refuses a required datatype, keep the asserted range and follow [Reasoner and datatype checks](quality.md#reasoner-and-datatype-checks).
7. **Check each property's use with a SHACL shape, not with OWL restrictions:** one node shape per class, one property shape per property, with `sh:class` or `sh:datatype`, and a cardinality (`shacl.md`, rule 5). A code-list property's shape lists the allowed values or checks the scheme (`shacl.md`, rule 4). *Why:* OWL follows the open-world assumption: "in the case of an OWL 2 document it may simply be missing (but possibly true)" (OWL 2 Primer, §2 "What is OWL 2?"), so an OWL cardinality never flags a missing value, and a SHACL shape does.
8. **Write each property with `rdfs:label`, `skos:definition` in the "property" form of the quality bar, and, for object and datatype properties, its domain and range**, and trace it to a competency question or an explicit requirement (`regression.md`, rule 1). *Why:* a property that neither needs is scope nobody asked for.

## Records stay out

9. **Define the class, not its instances.** The ontology holds `Loan`, its properties and its shapes; the loans themselves live in the lending system (`foundations.md`, policy 2). Ship one illustrative instance per class only inside a shapes test, marked as an illustration (`provenance.md`, rule 6), and pass that file to `scripts/check_code_lists.py` as data beside the modules, in that check only (`shacl.md`, rule 4): with definitions alone no property takes a code-list value, and the check fails rather than pass over nothing. The file never joins a module, a package or a store, which is what `provenance.md`, rule 6, means by "never loaded as data". *Why:* an instance in the ontology is a record that goes stale the next day.

## Links with facts of their own

10. **Let `foundations.md`, conceptual modelling rule 8, decide the kind of a link that is more than a pair of ends,** and enter that kind in the identity table.
    - The business tracks the link as a thing in its own right, with a number, a lifecycle or other records that point at it: it is a **class**, whatever the questions ask and whichever option policy 10 records.
    - Otherwise, a question or another requirement needs a fact of the link. One payment can settle several fines, each in part, and somebody asks how much of it went to one fine. Under option 4a the link is a **class**, a qualified relation with a property to each end. Under option 4b it is a **property**, and a reifier carries the facts.
    - Otherwise it is a **property**.

    *Why:* a reader who stops at "Property" without this rule leaves the amount out.

## Published rules and parameters

11. **A published rule or parameter in force may be a reference individual, once the owner has decided that it goes in** (`foundations.md`, policy 2; `conclusions.md`). Policy 2 allows it beside rule 9: the domain works by it, and it is no record of an event. One sentence, such as "a loan may last 30 days at most", can hold several things. Give a row to each one that the ontology needs:
    - what takes a value, here the longest time that a rule lets a loan last: a **property** of the rule, not of a loan, because the source states no fact about any one loan;
    - the value that the source fixes, here 30 days: a **reference individual**, a parameter. When the value is an entry of a governed list, it is a **code-list value** by the first test of rule 1 and gets no second row;
    - what the source requires, allows or forbids, here that a loan must not last longer: a **reference individual**, a rule, with that property leading to the value;
    - what a library's system is set to: no row, because it is a record (rule 9), also when it equals the value that the library's published policy fixes.

    Write a rule in your own words with its conditions and exceptions in the same text (`quality.md`, point 4), and link it to the terms it concerns. Cite its source as `quality.md`, "Soundness checks on every change", says, with the as-of date and the edition or effective date that policy 2 asks for. When you found no exception, record who looked and where. When a later edition changes the rule or no longer names an exception, the owner decides whether the new text governs. Record that decision, and keep the earlier text. To apply rules to facts, use the ledger (`conclusions.md`), which has its own fields for all of this. *Why:* a rule with its own IRI can be cited, linked to every term it concerns, and changed without a change to their definitions.

`templates/ontology-skeleton.ttl` shows each kind but the reference individual for a library (concepts, a code list, three classes, four object and datatype properties, one annotation property); `templates/shapes-skeleton.ttl` shows their shapes. `scripts/check_taxonomy.py` checks the mechanical part of rules 4 to 6 and 8, including that each object or datatype property's range matches its kind.
