# Which billed order lines have enough receipt evidence

Status: Decided  
Date: 2026-12-23  
Answers: [2026-12-23-receipt-evidence-answers.md](2026-12-23-receipt-evidence-answers.md)

## Context

A clerk has an invoice for ten lamps. The order says ten and the receipts say eight. Someone has to show that difference, with the record behind each number, before anybody decides what to do. Three mistakes are easy to make. Missing receipt records are read as "nothing arrived". A difference is reported as a payment hold that nobody placed. A supplier is paid for goods that went back.

## Decision

The owner chose the version of the system, made-up records and policy, and who reviews. The design below is the agent's, made under a standing delegation from the owner for this work; the owner can reverse it.

- **Four answers.** Enough, not enough with the shortage, nothing billed, or unknown with every reason.
- **Missing is unknown.** An answer needs two counts that agree, for what was received and for what was billed: the total that the order gives, and the sum of the receipts or invoice lines. Earlier versions looked for reasons to doubt a single count, and each review found one more way for it to be wrong. One extract held a receipt but not its later return. Another held only one of two invoices. Both gave "enough". Two counts from two tables rarely go wrong by the same amount.
- **No billed order line is left out.** One that says that something was billed is in the report, also when its invoice, or every invoice line, is not among the records. Its answer is then unknown.
- **A test leaves things out.** It takes complete records and leaves out every row, every value and every two of these. Each answer has to stay the same or become unknown.
- **Zero needs a written word.** An order line without any receipt gets the answer zero received only when whoever made the extract wrote down the date up to which it is complete. A total on the order, where there is one, must be zero too.
- **No shortage while goods here name no order line.** Goods can come without an order and be matched to one later. Until then the order's total does not have them, so both counts can say zero with the goods in the building. A shortage is then unknown, and the report names the receipt. Goods do not count for this once their records show that other order lines took all of them, in every unit that the receipt gives.
- **All records are put together first, and each order line is judged after that.** A return or a correction on another order line, or an id that is there twice, then counts against every order line it touches. A first version sorted the records by order line and checked them after that. It called ten lamps received that had all gone back, because the return stood on another line.
- **Contradictions are unknown.** That holds for totals that do not add up, two units without a conversion on record, a unit name that stands for no unit or for two, a record that is there twice, a record about one that is missing, more goods back than came, and a kind of receipt record that the tool does not know. The tool does not choose which record is right.
- **The policy is quoted and never applied.** A person names the passage that applies and the order line it is about. The tool checks that the quote is in the policy, word for word, and prints it beside the result. A tolerance or an exception changes no number and no answer.
- **Goods that came without an order count when a record matches them to one,** and only up to what came, in every unit that the records give. No total on the order says how much came, so this also needs the written date up to which the records are complete. Without it, a correction that is missing from the extract would go unseen. A match that names no such receipt gives unknown. So does a weight that only some of these records give, because the blank can hide that more was matched than came.
- **A hold comes from a hold record,** and stands on what the record names: the whole invoice, an invoice line, an order line or a receipt. When two records have the same id, the report says "unclear". Without one, the report says "none on record". A hold that fits no invoice line here is listed apart, so that none is lost.
- **Lines billed to one order line are compared together.** No record says which of two invoice lines a shortage belongs to.
- **The policy's words are found with the project's approved vocabulary,** through ontology-discovery's `terms.py`. The receipt check looks up each word again at its place. The vocabulary stays with the project that owns it.
- **One system's tables, in a file of their own.** The comparison knows nothing about Oracle. The first layout is Oracle Fusion Cloud 26D.
- **It belongs to ontology-validation,** which already checks answers against evidence without changing anything.

## Consequences

- The tool can be stricter than a policy. If a policy says to pass over an unknown kind of record, or to trust the receipts over the order's total, the answer is still unknown, with that passage beside it.
- An exception that allows payment before delivery still shows as "not enough". The reviewer sees the exception and decides.
- Tried on made-up records only. Units, matching and corrections differ between companies, so a company's own records need a check of their own first.
- Oracle's pages do not say whether the quantity of a correction carries its sign. The tool assumes that it does, and compares with the order's total where there is one.
- Services billed by amount, consignment stock, prepayments, credits and corrections of earlier invoices are not compared. An extract has to hold the columns that mark them; without these columns it is refused.
- An extract needs every invoice line that was billed to its order lines, not only those of one invoice. An order line without a total billed is unknown. So is one with receipts and without a total received, also when its receipts are complete.
- An order line that is not among the records, or that has no total billed and no invoice line here, is not seen.
- A mistake that Oracle carried into both tables passes into the answer.

## Alternatives considered

- **Apply the tolerance and the exceptions.** The answer would be closer to what the clerk needs. It would also be a reading of the policy by a tool, for a decision about money. A wrong reading would look like a fact.
- **Count missing receipts as zero.** Simple, and wrong whenever an extract is incomplete.
- **Split the shortage over the invoice lines.** Any rule for this would be invented.
- **Ask a language model to read the policy.** The words and passages can be found and checked without one, on a computer without a network.
