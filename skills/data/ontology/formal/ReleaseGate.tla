---------------------------- MODULE ReleaseGate ----------------------------
(***************************************************************************)
(* The order of events around one release candidate: its questions are      *)
(* asked, three authorities approve it, somebody changes it, and           *)
(* scripts/release_gate.py checks and issues it.                           *)
(*                                                                         *)
(* A candidate is its content, the versions it depends on and its uses,    *)
(* the parts that the "binds" digest covers.                               *)
(*   Validate  check_readiness.py writes a report on the candidate         *)
(*   Approve   a decision is written with the digest that check printed    *)
(*   Revise    a source, a dependency or the uses change                   *)
(*   Check     assess() finds everything in place; the files are in memory *)
(*   Issue     build_package.write() writes the release that was checked   *)
(*   Stop      last_look() finds a change, and the release is taken back   *)
(* Two constants break the gate on purpose:                                *)
(*   Covers    the parts an approval names; one left out is ignored        *)
(*   LastLook  FALSE leaves out the look at the inputs after the write     *)
(* Not modelled: refusals and who may decide (test_release_gate.py tries   *)
(* every combination), a crash, two runs at once, and false evidence.      *)
(***************************************************************************)
EXTENDS Naturals

CONSTANTS Covers, LastLook, MaxRevisions

Parts == {"content", "dependencies", "uses"}
Authorities == {"technical", "domain", "release"}

VARIABLES now, valid, approved, checked, issued, revisions
vars == <<now, valid, approved, checked, issued, revisions>>

Counts(some) == \E x \in some : \A p \in Covers : x[p] = now[p]

Init == /\ now = [p \in Parts |-> 1]
        /\ valid = {}
        /\ approved = [a \in Authorities |-> {}]
        /\ checked = {}
        /\ issued = {}
        /\ revisions = 0

Validate == /\ now \notin valid
            /\ valid' = valid \cup {now}
            /\ UNCHANGED <<now, approved, checked, issued, revisions>>

Approve(a) == /\ now \notin approved[a]
              /\ approved' = [approved EXCEPT ![a] = @ \cup {now}]
              /\ UNCHANGED <<now, valid, checked, issued, revisions>>

Revise == /\ revisions < MaxRevisions
          /\ \E p \in Parts : now' = [now EXCEPT ![p] = 3 - @]
          /\ revisions' = revisions + 1
          /\ UNCHANGED <<valid, approved, checked, issued>>

Check == /\ checked = {} /\ issued = {}
         /\ Counts(valid)
         /\ \A a \in Authorities : Counts(approved[a])
         /\ checked' = {now}
         /\ UNCHANGED <<now, valid, approved, issued, revisions>>

Issue == /\ checked # {}
         /\ LastLook => now \in checked
         /\ issued' = {[what |-> x, given |-> now] : x \in checked}
         /\ checked' = {}
         /\ UNCHANGED <<now, valid, approved, revisions>>

Stop == /\ LastLook /\ checked # {} /\ now \notin checked
        /\ checked' = {}
        /\ UNCHANGED <<now, valid, approved, issued, revisions>>

Next == Validate \/ (\E a \in Authorities : Approve(a)) \/ Revise \/ Check \/ Issue \/ Stop

Spec == Init /\ [][Next]_vars

(* What was issued had its questions answered and was approved by each authority, exactly as it is. *)
IssuedAsApproved == \A x \in issued : x.what \in valid /\ \A a \in Authorities : x.what \in approved[a]

(* At the moment of issue, what was issued was still the candidate as it is. *)
IssuedAsItIs == \A x \in issued : x.what = x.given

(* False on purpose: its counterexample shows that an unchanged candidate can be issued. *)
NeverIssued == issued = {}
=============================================================================
