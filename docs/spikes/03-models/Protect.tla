------------------------------ MODULE Protect ------------------------------
(* When may a write be confirmed, and when may the published promise go up?
   One blob on the real layouts, checked against every set of machines that may be
   lost. M machines at the start, M2 after growth. Codes: Need of Total shards.
   have[m] = shards synced on machine m.                                        *)
EXTENDS Naturals, FiniteSets
CONSTANTS M, M2, Need, Total, Promise, Promise2, Need2, Voters, Voters2, MayShrink, Bug
VARIABLES want, have, conf, n, prom, voters
vars == <<want, have, conf, n, prom, voters>>
All == 1..M2
RECURSIVE Sum(_, _)
Sum(f, s) == IF s = {} THEN 0 ELSE LET x == CHOOSE x \in s : TRUE IN f[x] + Sum(f, s \ {x})
Losses(p, cnt) == {s \in SUBSET (1..cnt) : Cardinality(s) = p}
Survives(f, p, cnt) == \A s \in Losses(p, cnt) : Sum(f, (1..cnt) \ s) >= Need
Spread(up) == \* shards as even as possible over the machines that are up
   LET c == Cardinality(up)  rank(m) == Cardinality({x \in up : x < m}) IN
   [m \in All |-> IF m \in up THEN (Total \div c) + (IF rank(m) < Total % c THEN 1 ELSE 0) ELSE 0]
MetaSafe(p, v) == (v \div 2) + 1 > p     \* some copy of every confirmed entry is left
Init == /\ \E down \in {{}, {M}} : want = Spread((1..M) \ down)
        /\ have = [m \in All |-> 0] /\ conf = FALSE /\ n = M /\ prom = Promise /\ voters = Voters
SyncAt(m) == /\ have[m] < want[m] /\ have' = [have EXCEPT ![m] = want[m]] /\ UNCHANGED <<want, conf, n, prom, voters>>
Confirm == /\ ~conf /\ conf' = TRUE
           /\ IF Bug = "fixed_count" THEN Sum(have, All) >= Total - 1 ELSE Survives(have, prom, n) /\ MetaSafe(prom, voters)
           /\ UNCHANGED <<want, have, n, prom, voters>>
Grow == /\ n < M2 /\ n' = M2 /\ UNCHANGED <<want, have, conf, prom, voters>>
AddVoters == /\ n = M2 /\ voters < Voters2 /\ voters' = Voters2 /\ UNCHANGED <<want, have, conf, n, prom>>
DropVoters == /\ MayShrink /\ voters > 5 /\ (Bug = "voters_shrink" \/ MetaSafe(prom, 5)) /\ voters' = 5 /\ UNCHANGED <<want, have, conf, n, prom>>
Convert == /\ n = M2 /\ conf /\ want' = Spread(1..M2) /\ have' = Spread(1..M2) /\ UNCHANGED <<conf, n, prom, voters>>
Raise == /\ n = M2 /\ prom < Promise2
         /\ (conf => Survives(have, Promise2, n)) \/ Bug = "promise_raised_early"
         /\ MetaSafe(Promise2, voters) \/ Bug = "voters_lag_promise"
         /\ prom' = Promise2 /\ UNCHANGED <<want, have, conf, n, voters>>
Next == Confirm \/ Grow \/ AddVoters \/ DropVoters \/ Convert \/ Raise \/ \E m \in All : SyncAt(m)
Spec == Init /\ [][Next]_vars
DataSafe == conf => Survives(have, prom, n)
VotersSafe == conf => MetaSafe(prom, voters)
Never_ConfirmedShort == ~(conf /\ Sum(have, All) < Total)
Never_Grown == ~(conf /\ prom = Promise2)
Never_ConfirmedOneDown == ~(conf /\ n = M /\ want[M] = 0)
=============================================================================
