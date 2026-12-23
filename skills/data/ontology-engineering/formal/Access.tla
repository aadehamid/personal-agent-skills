------------------------------- MODULE Access -------------------------------
(* Two callers ask reader.py the same question while the owner withdraws and restores what each may read.      *)
(* A view is what a caller may read: "all" holds the closed graph, "part" does not, and "none" is a refusal.    *)
(* An answer is named by the view it was built from, so an "all" answer holds the closed graph.                 *)
(*   Ask      reader.answer reads the access file in force: policy.view                                         *)
(*   Find     reader.build finds the answer in memory          Make    reader.build builds it from the view    *)
(*   Keep     reader.build keeps it, maybe long after a change (a late write)                                   *)
(*   Look     the last look at the permission, under the shared lock of handing_over                            *)
(*   Hand     the answer leaves, under the same lock: a query, a search, a conclusion or an export alike        *)
(*   Change   reader.apply under the lock alone, for a withdrawal or a grant; it also drops what was kept      *)
(* LastLook, KeyHasView and Locked each switch one safeguard off.                                               *)
EXTENDS Naturals

CONSTANTS Callers, MaxChanges, LastLook, KeyHasView, Locked

Views == {"all", "part", "none"}
Answers == {"all", "part"}

VARIABLES may, pc, seen, held, kept, changes, leaked
vars == <<may, pc, seen, held, kept, changes, leaked>>

TypeOK ==
    /\ may \in [Callers -> Views]
    /\ pc \in [Callers -> {"idle", "asked", "made", "ready", "looked"}]
    /\ seen \in [Callers -> Views]
    /\ held \in [Callers -> Answers]
    /\ kept \in [Answers -> Answers \cup {"nothing"}]
    /\ changes \in 0..MaxChanges
    /\ leaked \in BOOLEAN

Init ==
    /\ may \in [Callers -> Views]
    /\ pc = [c \in Callers |-> "idle"]
    /\ seen = [c \in Callers |-> "none"]
    /\ held = [c \in Callers |-> "part"]
    /\ kept = [k \in Answers |-> "nothing"]
    /\ changes = 0
    /\ leaked = FALSE

\* Where an answer is kept: under the view it was built from, or, with the switch off, under the question alone.
Key(c) == IF KeyHasView THEN seen[c] ELSE "part"

Ask(c) ==
    /\ pc[c] = "idle"
    /\ may[c] # "none"
    /\ seen' = [seen EXCEPT ![c] = may[c]]
    /\ pc' = [pc EXCEPT ![c] = "asked"]
    /\ UNCHANGED <<may, held, kept, changes, leaked>>

Find(c) ==
    /\ pc[c] = "asked"
    /\ kept[Key(c)] # "nothing"
    /\ held' = [held EXCEPT ![c] = kept[Key(c)]]
    /\ pc' = [pc EXCEPT ![c] = "ready"]
    /\ UNCHANGED <<may, seen, kept, changes, leaked>>

Make(c) ==
    /\ pc[c] = "asked"
    /\ kept[Key(c)] = "nothing"
    /\ held' = [held EXCEPT ![c] = seen[c]]
    /\ pc' = [pc EXCEPT ![c] = "made"]
    /\ UNCHANGED <<may, seen, kept, changes, leaked>>

Keep(c) ==
    /\ pc[c] = "made"
    /\ kept' = [kept EXCEPT ![Key(c)] = held[c]]
    /\ pc' = [pc EXCEPT ![c] = "ready"]
    /\ UNCHANGED <<may, seen, held, changes, leaked>>

\* The same view as at the start, or everything begins again.
Look(c) ==
    /\ pc[c] = "ready"
    /\ pc' = [pc EXCEPT ![c] = IF ~LastLook \/ may[c] = seen[c] THEN "looked" ELSE "idle"]
    /\ UNCHANGED <<may, seen, held, kept, changes, leaked>>

Hand(c) ==
    /\ pc[c] = "looked"
    /\ leaked' = (leaked \/ may[c] = "none" \/ (held[c] = "all" /\ may[c] # "all"))
    /\ pc' = [pc EXCEPT ![c] = "idle"]
    /\ UNCHANGED <<may, seen, held, kept, changes>>

\* With the lock, no change comes between a last look and the handing over that follows it.
Change(c, v) ==
    /\ changes < MaxChanges
    /\ v # may[c]
    /\ Locked => \A d \in Callers : pc[d] # "looked"
    /\ may' = [may EXCEPT ![c] = v]
    /\ kept' = [k \in Answers |-> "nothing"]
    /\ changes' = changes + 1
    /\ UNCHANGED <<pc, seen, held, leaked>>

Next == \E c \in Callers :
    \/ Ask(c) \/ Find(c) \/ Make(c) \/ Keep(c) \/ Look(c) \/ Hand(c)
    \/ \E v \in Views : Change(c, v)

Spec == Init /\ [][Next]_vars

\* No answer leaves for a caller who may not read, at that moment, everything that it was built from.
NothingClosedLeaves == ~leaked

\* Not an invariant: TLC must find a caller who gets the closed graph while it is permitted.
NobodyIsServed == ~\E c \in Callers : pc[c] = "looked" /\ held[c] = "all" /\ may[c] = "all"
=============================================================================
