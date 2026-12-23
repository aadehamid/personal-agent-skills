----------------------------- MODULE CaseClosure -----------------------------
(* One repaired case and one consumer that cannot be read from here. Its holder writes dated receipts of what it     *)
(* holds. Receipts can be late, can be delivered again, and can arrive after the case was closed and opened again.   *)
(* scripts/watch.py takes each Scan, Complain, Accept and Close under one lock, so each is one step here.           *)
(* Assumed: a receipt says truly what the consumer held at its own date. The model does not check honesty.          *)
EXTENDS Naturals

CONSTANTS
  Last,             \* the last day of the model
  Window,           \* how many days a look stays good
  Need,             \* how many days a repair is observed
  OwnDate,          \* a receipt counts from its own date, not from the day it is read
  AfterTrouble,     \* only looks after the last trouble of the case count
  AsksConsumer,     \* the consumer is looked at, and not only the source
  Observes,         \* the repair has to hold for Need days
  BindsAcceptance   \* an acceptance from before the last trouble does not count

Days == 1..Last
Never == 0

VARIABLES
  now,
  held,       \* for each day so far, whether the consumer held the repair: what is really so
  written,    \* the days on which a receipt was written; each can be delivered any number of times
  file,       \* the day of the receipt that lies here now, or Never
  good,       \* the day of the last good look, or Never when the last look was not good
  since,      \* the first day of the run of good looks
  trouble,    \* the day of the last trouble: the case was opened, reopened, or the consumer was found wrong
  accepted,   \* the day of the acceptance, or Never
  open,
  closings    \* how often the case was closed

vars == <<now, held, written, file, good, since, trouble, accepted, open, closings>>

Max(a, b) == IF a > b THEN a ELSE b

Init ==
  /\ now = 1 /\ held = [d \in Days |-> FALSE] /\ written = {} /\ file = Never /\ good = Never /\ since = Never
  /\ trouble = 1 /\ accepted = Never /\ open = TRUE /\ closings = 0

NextDay ==
  /\ now < Last /\ now' = now + 1
  /\ \E b \in BOOLEAN : held' = [held EXCEPT ![now + 1] = b]
  /\ UNCHANGED <<written, file, good, since, trouble, accepted, open, closings>>

Write == written' = written \cup {now}
         /\ UNCHANGED <<now, held, file, good, since, trouble, accepted, open, closings>>

Deliver == /\ \E d \in written : file' = d
           /\ UNCHANGED <<now, held, written, good, since, trouble, accepted, open, closings>>

(* What a look at the receipt gives. A closed case that it proves wrong is open again. *)
Seen == IF OwnDate THEN file ELSE now
LookGood == file # Never /\ held[file]
GoodAfter == IF LookGood THEN Seen ELSE Never
SinceAfter == IF ~LookGood THEN Never
              ELSE IF good # Never /\ Seen >= good /\ Seen - good <= Window THEN since ELSE Seen
Scan ==
  /\ file # Never
  /\ good' = GoodAfter /\ since' = SinceAfter
  /\ trouble' = IF LookGood THEN trouble ELSE now
  /\ open' = (open \/ ~LookGood)
  /\ UNCHANGED <<now, held, written, file, accepted, closings>>

(* Somebody reports the old answer. *)
Complain == /\ trouble' = now /\ open' = TRUE
            /\ UNCHANGED <<now, held, written, file, good, since, accepted, closings>>

Counts(look, from) ==
  /\ look # Never /\ now - look <= Window
  /\ AfterTrouble => look > trouble
  /\ Observes => look >= Max(from, trouble) + Need

Accept == /\ open /\ LookGood /\ (AfterTrouble => Seen > trouble)
          /\ good' = GoodAfter /\ since' = SinceAfter /\ accepted' = now
          /\ UNCHANGED <<now, held, written, file, trouble, open, closings>>

Close ==
  /\ open /\ closings < 2
  /\ AsksConsumer => LookGood /\ Counts(GoodAfter, SinceAfter)
  /\ accepted # Never
  /\ BindsAcceptance => accepted > trouble /\ accepted >= SinceAfter
  /\ good' = GoodAfter /\ since' = SinceAfter
  /\ open' = FALSE /\ closings' = closings + 1
  /\ UNCHANGED <<now, held, written, file, trouble, accepted>>

Next == NextDay \/ Write \/ Deliver \/ Scan \/ Complain \/ Accept \/ Close
Spec == Init /\ [][Next]_vars

TypeOK == /\ now \in Days /\ written \subseteq Days /\ {file, good, since, accepted} \subseteq 0..Last
          /\ trouble \in Days /\ closings \in 0..2

Closes == open /\ ~open'
(* When the case is closed, the consumer really held the repair on a day after the last trouble, not long ago. *)
RepairWasThere == [][Closes => \E d \in Days : d > trouble /\ d <= now /\ now - d <= Window /\ held[d]]_vars
(* It held it on two days that lie at least Need apart, and the later one is Need days after the last trouble. *)
RepairWasObserved ==
  [][Closes => \E d, e \in Days : held[d] /\ held[e] /\ d <= now /\ d >= e + Need /\ d >= trouble + Need]_vars
(* The owner accepted it after the last trouble. *)
AcceptedThisRepair == [][Closes => accepted > trouble]_vars
(* A look that finds the old answer opens the case, or leaves it open. *)
StaleReopens == [][(trouble' = now /\ trouble' # trouble) => open']_vars

(* These must fail: they show that a case is closed, opened again, and closed again. *)
NeverClosed == open
NeverReopened == ~(open /\ closings = 1)
NeverClosedAgain == closings < 2
=============================================================================
