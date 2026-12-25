------------------------------ MODULE Rollout ------------------------------
(***************************************************************************)
(* One consumer moves to another release and back, as scripts/rollout.py   *)
(* does it: a store with two slots, and copies that other people refresh.  *)
(*                                                                         *)
(*   Approve    a person approves the new release as its files are now     *)
(*   Edit       somebody changes those files                               *)
(*   Move       rollout.py move: the approved files are in memory, slot b  *)
(*              is emptied                                                 *)
(*   Part Rest  the load arrives in two pieces                             *)
(*   Switch     deliver.py found the slot right and changes its record     *)
(*   Crash      the run dies; what it wrote stays                          *)
(*   Back       rollout.py back: the old release goes into slot a again    *)
(*   Refresh    a holder brings one copy to the side that was asked for    *)
(*   Stray      an offline copy comes back with either release             *)
(*   Damage     the slot in use loses a part of its content                *)
(*   Act        the consumer pays on an answer of the new release, and the *)
(*              answer proves wrong                                        *)
(*   Repair     the owner of that payment puts it right, on record         *)
(*                                                                         *)
(* At, MayUse and Verdict are the rules of rollout.py status. The          *)
(* invariants compare them with what the store and the copies really hold. *)
(* At is of one moment. The script cannot stop time, so it looks at        *)
(* everything twice and counts only what was the same both times.          *)
(* Five constants break the rules on purpose, each by FALSE:               *)
(*   Binds         move compares the approval with the files               *)
(*   ChecksLoad    deliver.py looks at the slot before the switch          *)
(*   AsksCopies    status looks at every copy, not at the store alone      *)
(*   LooksInside   status looks at the content, not at the version number  *)
(*   AsksHarm      status asks what was done and cannot be switched back   *)
(* Not modelled: the comparison of answers, dates, who may approve, a      *)
(* change of the old release's files or of the rollout file, two runs at   *)
(* once, a copy that changes there and back between the two looks, and a   *)
(* consumer that does not ask status before it reads.                      *)
(***************************************************************************)
EXTENDS Naturals

CONSTANTS Copies, Binds, ChecksLoad, AsksCopies, LooksInside, AsksHarm, MaxFaults

VARIABLES file,      \* the new release's files: "new", or "edited" after a change
          approved,  \* what a person approved
          slot,      \* what each slot holds: a release, "empty" or "half"
          current,   \* deliver.py's record: the slot in use and the version it names
          loading,   \* the load that runs, or none
          copy,      \* the release that each copy holds
          asked,     \* the side of the last step, or "" before the first
          moved,     \* the release that the journal's last move names
          harm,      \* "none", "open" or "repaired"
          faults
vars == <<file, approved, slot, current, loading, copy, asked, moved, harm, faults>>

(* ---- the rules of status ---- *)
Side(x) == IF x = "old" THEN "before"
           ELSE IF x = moved /\ x = file THEN "after" ELSE "none"
Store == IF LooksInside THEN slot[current.slot] ELSE current.version
Units == {Side(Store)} \cup (IF AsksCopies THEN {Side(copy[c]) : c \in Copies} ELSE {})
At == IF "none" \in Units THEN "unknown"
      ELSE IF Units = {"before"} THEN "before"
      ELSE IF Units = {"after"} THEN "after" ELSE "partial"
MayUse == At = "before" \/ (At = "after" /\ asked = "after")
Verdict == IF asked = "" THEN IF At = "before" THEN "not started" ELSE "under way"
           ELSE IF At # asked THEN "under way"
           ELSE IF AsksHarm /\ harm = "open" THEN "repair open"
           ELSE IF asked = "after" THEN "moved" ELSE "restored"

(* ---- what happens ---- *)
Init == /\ file = "new" /\ approved = {} /\ moved = "none"
        /\ slot = [s \in {"a", "b"} |-> IF s = "a" THEN "old" ELSE "empty"]
        /\ current = [slot |-> "a", version |-> "old"]
        /\ loading = {} /\ asked = "" /\ harm = "none" /\ faults = 0
        /\ copy = [c \in Copies |-> "old"]

Fault == faults < MaxFaults /\ faults' = faults + 1

Approve == /\ file \notin approved /\ approved' = approved \cup {file}
           /\ UNCHANGED <<file, slot, current, loading, copy, asked, moved, harm, faults>>

Edit == /\ Fault /\ file' = IF file = "new" THEN "edited" ELSE "new"
        /\ UNCHANGED <<approved, slot, current, loading, copy, asked, moved, harm>>

Load(what, into) == /\ loading' = {[what |-> what, into |-> into]}
                    /\ slot' = [slot EXCEPT ![into] = "empty"]

Move == /\ loading = {} /\ asked # "before" /\ current.slot = "a"
        /\ Binds => file \in approved
        /\ asked = "" => At = "before"
        /\ Load(file, "b")
        /\ asked' = "after" /\ moved' = file
        /\ UNCHANGED <<file, approved, current, copy, harm, faults>>

Part == /\ \E l \in loading : slot[l.into] = "empty" /\ slot' = [slot EXCEPT ![l.into] = "half"]
        /\ UNCHANGED <<file, approved, current, loading, copy, asked, moved, harm, faults>>

Rest == /\ \E l \in loading : slot[l.into] = "half" /\ slot' = [slot EXCEPT ![l.into] = l.what]
        /\ UNCHANGED <<file, approved, current, loading, copy, asked, moved, harm, faults>>

Switch == /\ \E l \in loading : /\ ChecksLoad => slot[l.into] = l.what
                                /\ current' = [slot |-> l.into, version |-> l.what]
          /\ loading' = {}
          /\ UNCHANGED <<file, approved, slot, copy, asked, moved, harm, faults>>

Crash == /\ Fault /\ loading # {} /\ loading' = {}
         /\ UNCHANGED <<file, approved, slot, current, copy, asked, moved, harm>>

Back == /\ loading = {} /\ moved # "none"
        /\ asked = "after" \/ current.slot = "b"
        /\ asked' = "before"
        /\ IF current.slot = "b" THEN Load("old", "a") ELSE UNCHANGED <<loading, slot>>
        /\ UNCHANGED <<file, approved, current, copy, moved, harm, faults>>

Wanted == IF asked = "after" THEN file ELSE "old"

Refresh(c) == /\ copy[c] # Wanted /\ copy' = [copy EXCEPT ![c] = Wanted]
              /\ UNCHANGED <<file, approved, slot, current, loading, asked, moved, harm, faults>>

Stray(c) == /\ Fault /\ \E x \in {"old", moved} \ {"none", copy[c]} : copy' = [copy EXCEPT ![c] = x]
            /\ UNCHANGED <<file, approved, slot, current, loading, asked, moved, harm>>

Damage == /\ Fault /\ current.slot = "b" /\ slot[current.slot] # "half"
          /\ slot' = [slot EXCEPT ![current.slot] = "half"]
          /\ UNCHANGED <<file, approved, current, loading, copy, asked, moved, harm>>

Act == /\ MayUse /\ At = "after" /\ harm = "none" /\ harm' = "open"
       /\ UNCHANGED <<file, approved, slot, current, loading, copy, asked, moved, faults>>

Repair == /\ harm = "open" /\ harm' = "repaired"
          /\ UNCHANGED <<file, approved, slot, current, loading, copy, asked, moved, faults>>

Next == \/ Approve \/ Edit \/ Move \/ Part \/ Rest \/ Switch \/ Crash \/ Back \/ Damage \/ Act \/ Repair
        \/ \E c \in Copies : Refresh(c) \/ Stray(c)

Spec == Init /\ [][Next]_vars

(* ---- safety: what must hold at every moment, whoever does or omits what ---- *)
Whole(x) == slot[current.slot] = x /\ \A c \in Copies : copy[c] = x

(* The consumer uses one whole release everywhere, the old one or one that a person approved. *)
UseIsWhole == MayUse => Whole("old") \/ \E x \in approved : Whole(x)

(* "Restored" means the old release everywhere, and nothing left undone that a switch cannot undo. *)
RestoredIsTrue == Verdict = "restored" => Whole("old") /\ harm # "open"

(* A load that was cut off or that nobody approved never becomes the store's current copy. *)
CurrentWasWhole == current.version \in {"old"} \cup approved
SwitchesAreWhole == [][slot[current'.slot] = current'.version]_current

(* False on purpose: the counterexamples show that a consumer can get there and come back. *)
NeverMoved == Verdict # "moved"
NeverRestored == Verdict # "restored"

(* ---- recovery: what happens in the end, and only under these conditions ---- *)
RunsEnd == WF_vars(Part) /\ WF_vars(Rest) /\ WF_vars(Switch)
OperatorRepeats == WF_vars(asked = "before" /\ Back)
HoldersAct == \A c \in Copies : WF_vars(asked = "before" /\ Refresh(c))
OwnersRepair == WF_vars(Repair)

Recovers == Spec /\ RunsEnd /\ OperatorRepeats /\ HoldersAct /\ OwnersRepair
NoRepeat == Spec /\ RunsEnd /\ HoldersAct /\ OwnersRepair
NoHolder == Spec /\ RunsEnd /\ OperatorRepeats /\ OwnersRepair
NoOwner == Spec /\ RunsEnd /\ OperatorRepeats /\ HoldersAct

RestoredInTheEnd == asked = "before" ~> Verdict = "restored"
=============================================================================
