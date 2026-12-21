------------------------------- MODULE Budget -------------------------------
(* Two or more workers share one spending allowance kept in budget.py's ledger. Each key is one attempt at a  *)
(* worker's step. Each action is one ledger operation, which budget.py runs under the ledger's lock:          *)
(*   Reserve      budget.transact(reserve)      ReadBudget + WriteReserve: the same rule with no lock         *)
(*   Timeout      budget.transact(timeout)      Settle    budget.transact(settle)                             *)
(*   Release      budget.transact(release)      Interrupt a worker stops between reading and writing          *)
(* A worker that restarts keeps nothing in memory: its open keys stay in the ledger, where Timeout, Settle    *)
(* and Release still apply, so resuming is the same actions. Delivering an operation again for a key already *)
(* past it changes nothing in budget.py, so it is a stutter step here; the tests check the ledger's bytes.    *)
EXTENDS Naturals, FiniteSets

CONSTANTS Workers, Limit, Amount, MaxAttempts, Atomic

Keys == Workers \X (1..MaxAttempts)
Closed == {"settled", "released"}

VARIABLES state, cost, pc, seen
vars == <<state, cost, pc, seen>>

RECURSIVE Sum(_, _)
Sum(S, f) == IF S = {} THEN 0 ELSE LET k == CHOOSE k \in S : TRUE IN f[k] + Sum(S \ {k}, f)

Held == Sum({k \in Keys : state[k] \in {"reserved", "unknown"}}, [k \in Keys |-> Amount])
Committed == Sum({k \in Keys : state[k] = "settled"}, cost)

\* The next attempt a worker may start: unused, and every earlier attempt is settled or released.
Startable(w, n) == state[<<w, n>>] = "none" /\ \A m \in 1..(n - 1) : state[<<w, m>>] \in Closed

TypeOK ==
    /\ state \in [Keys -> {"none", "reserved", "unknown", "settled", "released"}]
    /\ cost \in [Keys -> 0..Amount]
    /\ pc \in [Workers -> {"idle", "read"}]
    /\ seen \in [Workers -> 0..(Amount * Cardinality(Keys))]

Init ==
    /\ state = [k \in Keys |-> "none"]
    /\ cost = [k \in Keys |-> 0]
    /\ pc = [w \in Workers |-> "idle"]
    /\ seen = [w \in Workers |-> 0]

\* budget.reserve: check and hold in one step under the lock.
Reserve(w, n) ==
    /\ Atomic
    /\ Startable(w, n)
    /\ Held + Committed + Amount <= Limit
    /\ state' = [state EXCEPT ![<<w, n>>] = "reserved"]
    /\ UNCHANGED <<cost, pc, seen>>

\* The broken variant: read the totals, then hold on what was read.
ReadBudget(w) ==
    /\ ~Atomic
    /\ pc[w] = "idle"
    /\ \E n \in 1..MaxAttempts : Startable(w, n)
    /\ seen' = [seen EXCEPT ![w] = Held + Committed]
    /\ pc' = [pc EXCEPT ![w] = "read"]
    /\ UNCHANGED <<state, cost>>

WriteReserve(w, n) ==
    /\ ~Atomic
    /\ pc[w] = "read"
    /\ Startable(w, n)
    /\ seen[w] + Amount <= Limit
    /\ state' = [state EXCEPT ![<<w, n>>] = "reserved"]
    /\ pc' = [pc EXCEPT ![w] = "idle"]
    /\ UNCHANGED <<cost, seen>>

Interrupt(w) ==
    /\ pc[w] = "read"
    /\ pc' = [pc EXCEPT ![w] = "idle"]
    /\ UNCHANGED <<state, cost, seen>>

Timeout(k) ==
    /\ state[k] = "reserved"
    /\ state' = [state EXCEPT ![k] = "unknown"]
    /\ UNCHANGED <<cost, pc, seen>>

Settle(k, c) ==
    /\ state[k] \in {"reserved", "unknown"}
    /\ state' = [state EXCEPT ![k] = "settled"]
    /\ cost' = [cost EXCEPT ![k] = c]
    /\ UNCHANGED <<pc, seen>>

Release(k) ==
    /\ state[k] = "reserved"
    /\ state' = [state EXCEPT ![k] = "released"]
    /\ UNCHANGED <<cost, pc, seen>>

Next ==
    \/ \E w \in Workers, n \in 1..MaxAttempts : Reserve(w, n) \/ WriteReserve(w, n)
    \/ \E w \in Workers : ReadBudget(w) \/ Interrupt(w)
    \/ \E k \in Keys : Timeout(k) \/ Release(k) \/ \E c \in 0..Amount : Settle(k, c)

Spec == Init /\ [][Next]_vars

\* Reservations plus committed spend never pass the limit.
WithinLimit == Held + Committed <= Limit

\* A later attempt exists only once every earlier attempt of the worker's step is settled or released, so an
\* unknown outcome never leads to another attempt.
NoBlindRetry ==
    \A w \in Workers, n \in 1..MaxAttempts :
        state[<<w, n>>] # "none" => \A m \in 1..(n - 1) : state[<<w, m>>] \in Closed
=============================================================================
