---------------------------- MODULE MissedChange ----------------------------
(* One watched item and one use that rests on it. The world may change at any time, the message about it may be      *)
(* lost, a look may fail, and a person may dismiss a case while something new arrives. scripts/watch.py takes each   *)
(* Scan, Report and Dismiss under one lock, so each is one step here.                                                *)
(* The pin and the uses that rest on the item stay as they are here. The tests cover a change of either.            *)
(* Assumed: a person who dismisses a case judges rightly what they have read. The model does not check judgement.   *)
EXTENDS Naturals, Sequences

CONSTANTS
  Benign, Harmful,   \* contents that differ from the pin: harmless ones, and ones that make the use wrong
  Window,            \* how many days a comparison stays good
  MaxChanges,        \* how often the world changes, and how often the source becomes unreachable
  Reconciles,        \* scans run, and not only when a message arrives
  FailIsNoLook,      \* a look that failed does not count as a comparison
  LooksExpire,       \* a comparison is good for Window days and no longer
  BindsReview,       \* a dismissal names the review digest of the case as it is now
  LooksAgain         \* a dismissal looks at the item first

Pin == "pinned"
Contents == {Pin} \cup Benign \cup Harmful
None == "none"
Unread == [found |-> {}, told |-> <<>>, latest |-> "unread"]

VARIABLES
  there,      \* what the source holds now
  up,         \* whether the source can be read
  mail,       \* messages on their way
  open,       \* whether the item has an open case
  found,      \* the contents that the open case holds as findings
  told,       \* the reports in the open case, in order, each with the content it is about
  latest,     \* what the last look saw: a content, "failed" or "none"
  accepted,   \* contents dismissed as false alarms
  age,        \* days since the last comparison; Window + 1 stands for longer, and for never
  read,       \* what a person has read of the open case, or Unread
  changes, faults,
  unseen,     \* ghost: the source changed after the last comparison
  real        \* ghost: the days since the source was really compared, whatever the tool believes

vars == <<there, up, mail, open, found, told, latest, accepted, age, read, changes, faults, unseen, real>>

Review == [found |-> found, told |-> told, latest |-> latest]
Supported == ~open /\ (LooksExpire => age <= Window)

Init ==
  /\ there = Pin /\ up = TRUE /\ mail = {} /\ open = FALSE /\ found = {} /\ told = <<>> /\ latest = None
  /\ accepted = {} /\ age = Window + 1 /\ read = Unread /\ changes = 0 /\ faults = 0 /\ unseen = TRUE
  /\ real = Window + 1

Change ==
  /\ changes < MaxChanges
  /\ \E v \in Contents \ {there}, lost \in BOOLEAN :
       /\ there' = v
       /\ mail' = IF lost THEN mail ELSE mail \cup {v}
  /\ changes' = changes + 1 /\ unseen' = TRUE
  /\ UNCHANGED <<up, open, found, told, latest, accepted, age, read, faults, real>>

GoDown == up /\ faults < MaxChanges /\ up' = FALSE /\ faults' = faults + 1
          /\ UNCHANGED <<there, mail, open, found, told, latest, accepted, age, read, changes, unseen, real>>
ComeUp == ~up /\ up' = TRUE
          /\ UNCHANGED <<there, mail, open, found, told, latest, accepted, age, read, changes, faults, unseen, real>>

NextDay == age' = (IF age > Window THEN age ELSE age + 1) /\ real' = (IF real > Window THEN real ELSE real + 1)
           /\ UNCHANGED <<there, up, mail, open, found, told, latest, accepted, read, changes, faults, unseen>>

(* What one look leaves: the case opens or grows, or nothing is added. *)
Matches == there \in accepted \cup {Pin}
AfterLook ==
  /\ latest' = IF up THEN there ELSE "failed"
  /\ age' = IF up \/ ~FailIsNoLook THEN 0 ELSE age
  /\ unseen' = IF up THEN FALSE ELSE unseen
  /\ real' = IF up THEN 0 ELSE real

Scan ==
  /\ Reconciles
  /\ AfterLook
  /\ open' = (open \/ IF up THEN ~Matches ELSE FailIsNoLook)
  /\ found' = IF up /\ ~Matches THEN found \cup {there} ELSE found
  /\ UNCHANGED <<there, up, mail, told, accepted, read, changes, faults>>

Report ==
  /\ \E v \in mail : mail' = mail \ {v} /\ told' = Append(told, v)
  /\ open' = TRUE
  /\ UNCHANGED <<there, up, found, latest, accepted, age, read, changes, faults, unseen, real>>

Read == open /\ read' = Review
        /\ UNCHANGED <<there, up, mail, open, found, told, latest, accepted, age, changes, faults, unseen, real>>

(* The person judges what they read: no harmful finding, and the last look they saw was made. *)
Harmless(r) == r.found \cap Harmful = {} /\ r.latest \notin Harmful \cup {"failed"}

Dismiss ==
  /\ open /\ read # Unread /\ Harmless(read)
  /\ LET seen == IF LooksAgain THEN (IF up THEN there ELSE "failed") ELSE latest
         more == IF seen \in {None, "failed"} \cup accepted \cup {Pin} THEN found ELSE found \cup {seen}
     IN /\ seen # "failed"
        /\ BindsReview => read = [found |-> more, told |-> told, latest |-> seen]
        /\ latest' = seen
        /\ accepted' = IF seen \in {None, Pin} THEN accepted ELSE accepted \cup {seen}
  /\ IF LooksAgain THEN age' = 0 /\ unseen' = FALSE /\ real' = 0 ELSE UNCHANGED <<age, unseen, real>>
  /\ open' = FALSE /\ found' = {} /\ told' = <<>> /\ read' = Unread
  /\ UNCHANGED <<there, up, mail, changes, faults>>

Next == Change \/ GoDown \/ ComeUp \/ NextDay \/ Scan \/ Report \/ Read \/ Dismiss
Spec == Init /\ [][Next]_vars

(* Safety. *)
TypeOK == /\ there \in Contents /\ latest \in Contents \cup {None, "failed"} /\ age \in 0..(Window + 1)
          /\ found \subseteq Benign \cup Harmful /\ accepted \subseteq Benign \cup Harmful
(* A supported use rests on a comparison of the last Window days; only a change after it can be harmful and unseen. *)
SupportIsEarned == Supported => real <= Window /\ (there \in Harmful => unseen)
(* What was found harmful is never accepted, so it cannot come back unnoticed. *)
HarmIsNeverAccepted == accepted \cap Harmful = {}
(* A case ends only while the source holds what was read and judged. *)
EndsOnWhatIsThere == [][open /\ ~open' => there \in accepted' \cup {Pin}]_vars

(* A report that arrives after somebody read the case makes that reading void, also when it says nothing new. *)
ReportsUnsettle == [][Len(told') > Len(told) => read # Review']_vars

(* Progress, under stated conditions: the scans go on, and an unreachable source comes back. *)
Fair == Spec /\ WF_vars(Scan) /\ WF_vars(ComeUp)
FoundInTheEnd == <>[](there \in Harmful) => <>[](open)

(* These must fail: they show that the interesting states are reached. *)
NeverSupported == ~Supported
NeverDismissed == accepted = {}
NeverSuspended == ~(open /\ found \cap Harmful # {})
=============================================================================
