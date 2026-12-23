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
  NoGaps,           \* a gap longer than Window starts the days again
  FreshAcceptance,  \* nobody accepts on a look that is too old
  BindsAcceptance   \* an acceptance counts only for the run of good looks in which it was given

Days == 1..Last
Never == 0

VARIABLES
  now,
  held,       \* for each day so far, whether the consumer held the repair: what is really so
  written,    \* the days on which a receipt was written; each can be delivered any number of times
  file,       \* the day of the receipt that lies here now, or Never
  first,      \* the first and the last day of the present run of good looks, or Never when there is none
  latest,
  trouble,    \* the day of the last trouble: the case was opened, reopened, or the consumer was found wrong
  accepted,   \* the first day of the run that was accepted, or Never
  open,
  closings,   \* how often the case was closed
  looks       \* only for the properties: the true days of all looks that were good and later than the last trouble

vars == <<now, held, written, file, first, latest, trouble, accepted, open, closings, looks>>

Init ==
  /\ now = 1 /\ held = [d \in Days |-> FALSE] /\ written = {} /\ file = Never /\ first = Never /\ latest = Never
  /\ trouble = 1 /\ accepted = Never /\ open = TRUE /\ closings = 0 /\ looks = {}

NextDay ==
  /\ now < Last /\ now' = now + 1
  /\ \E b \in BOOLEAN : held' = [held EXCEPT ![now + 1] = b]
  /\ UNCHANGED <<written, file, first, latest, trouble, accepted, open, closings, looks>>

Write == /\ written' = written \cup {now}
         /\ UNCHANGED <<now, held, file, first, latest, trouble, accepted, open, closings, looks>>

Deliver == /\ \E d \in written : file' = d
           /\ UNCHANGED <<now, held, written, first, latest, trouble, accepted, open, closings, looks>>

(* What a look at the receipt gives: wrong, good, or good and too old to count. *)
Seen == IF OwnDate THEN file ELSE now
Wrong == ~held[file]
Counts == ~Wrong /\ (AfterTrouble => Seen > trouble)
CarriesOn == latest # Never /\ Seen >= latest /\ (NoGaps => Seen - latest <= Window)
FirstAfter == IF ~Counts THEN Never ELSE IF CarriesOn THEN first ELSE Seen
LatestAfter == IF Counts THEN Seen ELSE Never
(* A look that proves a closed case wrong opens it again. *)
Look ==
  /\ file # Never
  /\ first' = FirstAfter /\ latest' = LatestAfter
  /\ looks' = IF Wrong THEN {} ELSE IF file > trouble THEN looks \cup {file} ELSE looks
  /\ trouble' = IF Wrong THEN now ELSE trouble

Scan == /\ Look /\ open' = (open \/ Wrong)
        /\ UNCHANGED <<now, held, written, file, accepted, closings>>

(* Somebody reports the old answer. *)
Complain == /\ trouble' = now /\ open' = TRUE /\ first' = Never /\ latest' = Never /\ looks' = {}
            /\ UNCHANGED <<now, held, written, file, accepted, closings>>

Fresh == now - LatestAfter <= Window

Accept == /\ open /\ Look /\ Counts /\ (FreshAcceptance => Fresh)
          /\ accepted' = FirstAfter
          /\ UNCHANGED <<now, held, written, file, open, closings>>

Shown == Counts /\ Fresh /\ (Observes => LatestAfter - FirstAfter >= Need)

Close ==
  /\ open /\ closings < 2 /\ Look
  /\ AsksConsumer => Shown
  /\ accepted # Never /\ (BindsAcceptance => accepted = FirstAfter)
  /\ open' = FALSE /\ closings' = closings + 1
  /\ UNCHANGED <<now, held, written, file, accepted>>

Next == NextDay \/ Write \/ Deliver \/ Scan \/ Complain \/ Accept \/ Close
Spec == Init /\ [][Next]_vars

TypeOK == /\ now \in Days /\ written \subseteq Days /\ {file, first, latest, accepted} \subseteq 0..Last
          /\ trouble \in Days /\ closings \in 0..2 /\ looks \subseteq Days

Closes == open /\ ~open'
Recent(d) == d > trouble /\ d <= now /\ now - d <= Window /\ held[d]
(* When the case is closed, the consumer really held the repair on a day after the last trouble, not long ago. *)
RepairWasThere == [][Closes => \E d \in Days : Recent(d)]_vars
(* It was really looked at on two days after the last trouble that lie Need apart, with no gap in between that is
   longer than Window. *)
RepairWasObserved ==
  [][Closes => \E s, e \in looks' : /\ e >= s + Need
                                    /\ \A d \in s..(e - 1) : \E l \in looks' : l > d /\ l <= d + Window]_vars
(* Whoever accepted it could see that the consumer held it not long before. *)
AcceptedWhatWasThere == [][Accept => \E d \in Days : Recent(d)]_vars
(* The owner accepted it after the last trouble. *)
AcceptedThisRepair == [][Closes => accepted > trouble]_vars
StaleReopens == [][(trouble' = now /\ trouble' # trouble) => open']_vars

(* These must fail: they show that a case is closed, opened again, and closed again. *)
NeverClosed == open
NeverReopened == ~(open /\ closings = 1)
NeverClosedAgain == closings < 2
=============================================================================
