-------------------------------- MODULE Ship --------------------------------
(* Shipping the log to the blob store at the same time as the Raft round.
   The owner's rule: a change is confirmed only when a voter majority AND the blob store have it,
   so losing every voter's log loses nothing confirmed.
   A shipped piece is [term, from, body]: the leader of term says "from position `from` on, the log is body".
   Pieces may land late, or never. Restore(pieces) is what we get when only the pieces survive.          *)
EXTENDS Naturals, Sequences, FiniteSets, TLC
CONSTANTS N,          \* three voters, interchangeable
          Whole,      \* TRUE: a new leader ships its whole unflushed log again. FALSE: it reads where the shipped log ends, and goes on (this breaks)
          MaxTerm, MaxId, Bug
VARIABLES term, log, role, sent, landed, next, id, acked
vars == <<term, log, role, sent, landed, next, id, acked>>
Alike == Permutations(N)
Quorum(s) == Cardinality(s) >= 2
Min(a, b) == IF a < b THEN a ELSE b
Init == /\ term = [n \in N |-> 0] /\ log = [n \in N |-> <<>>] /\ role = [n \in N |-> "follower"]
        /\ sent = {} /\ landed = <<>> /\ next = [n \in N |-> 0] /\ id = 0 /\ acked = <<>>
Last(l) == IF l = <<>> THEN 0 ELSE l[Len(l)].t
Newer(a, b) == Last(a) > Last(b) \/ (Last(a) = Last(b) /\ Len(a) >= Len(b))

\* ---- what a restore reads: pieces by term, then by position; a piece replaces everything from its start on
Put(s, p) == IF p.from > Len(s) + 1 THEN s ELSE SubSeq(s, 1, p.from - 1) \o p.body
Before(p, q) == p.term < q.term \/ (p.term = q.term /\ p.from < q.from)
RECURSIVE InOrder(_, _)
InOrder(s, S) == IF S = {} THEN s ELSE LET p == CHOOSE x \in S : \A y \in S : y = x \/ Before(x, y) IN InOrder(Put(s, p), S \ {p})
RECURSIVE AsLanded(_, _)
AsLanded(s, l) == IF l = <<>> THEN s ELSE AsLanded(Put(s, Head(l)), Tail(l))
Pieces == {landed[i] : i \in 1..Len(landed)}
Restore == IF Bug = "arrival_order" THEN AsLanded(<<>>, landed) ELSE InOrder(<<>>, Pieces)
Same(a, b) == LET R == {k \in 0..Min(Len(a), Len(b)) : \A i \in 1..k : a[i] = b[i]} IN CHOOSE k \in R : \A j \in R : j <= k

\* ---- Raft, reduced: an election is one step, a follower takes the leader's whole log in one step
Elect(n, t) == /\ t <= MaxTerm /\ \A m \in N : role[m] = "follower" \/ term[m] < t
               /\ \E Q \in SUBSET N : /\ n \in Q /\ Quorum(Q) /\ \A m \in Q : term[m] < t /\ Newer(log[n], log[m])
                                      /\ term' = [m \in N |-> IF m \in Q THEN t ELSE term[m]]
                                      /\ role' = [m \in N |-> IF m = n THEN "leader" ELSE IF m \in Q THEN "follower" ELSE role[m]]
               /\ next' = [next EXCEPT ![n] = 0] /\ UNCHANGED <<log, sent, landed, id, acked>>
Append1(n) == /\ role[n] = "leader" /\ id < MaxId /\ id' = id + 1 /\ log' = [log EXCEPT ![n] = Append(@, [t |-> term[n], v |-> id + 1])]
              /\ UNCHANGED <<term, role, sent, landed, next, acked>>
Copy(n, m) == /\ role[n] = "leader" /\ m # n /\ term[m] <= term[n] /\ (log[m] # log[n] \/ term[m] < term[n])
              /\ log' = [log EXCEPT ![m] = log[n]] /\ term' = [term EXCEPT ![m] = term[n]] /\ role' = [role EXCEPT ![m] = "follower"]
              /\ UNCHANGED <<sent, landed, next, id, acked>>

\* ---- shipping. The first piece of a new leader goes up to the end of its log, in one piece.
Look(n) == /\ role[n] = "leader" /\ next[n] = 0
           /\ next' = [next EXCEPT ![n] = IF Bug = "start_at_own_end" THEN Len(log[n]) + 1 ELSE IF Whole THEN 1 ELSE Same(log[n], Restore) + 1]
           /\ UNCHANGED <<term, log, role, sent, landed, id, acked>>
Send(n) == /\ role[n] = "leader" /\ next[n] > 0 /\ next[n] <= Len(log[n])
           /\ LET upto == IF Bug = "first_piece_in_parts" THEN next[n] ELSE Len(log[n]) IN
              /\ sent' = sent \cup {[term |-> term[n], from |-> next[n], body |-> SubSeq(log[n], next[n], upto)]}
              /\ next' = [next EXCEPT ![n] = upto + 1]
           /\ UNCHANGED <<term, log, role, landed, id, acked>>
Land(p) == /\ p \in sent /\ p \notin Pieces /\ landed' = Append(landed, p) /\ UNCHANGED <<term, log, role, sent, next, id, acked>>

\* ---- confirming. The leader knows its own pieces: all of them up to i must have landed.
Mine(n) == {p \in sent : p.term = term[n]}
Covered(n, i) == /\ next[n] > i /\ \A p \in Mine(n) : p.from <= i => p \in Pieces
Confirm(n, i) ==
   /\ i > Len(acked) /\ (i = Len(acked) + 1 \/ Bug = "ignore_gaps") /\ role[n] = "leader" /\ i <= Len(log[n])
   /\ (Bug = "ship_is_enough" \/ (Quorum({m \in N : term[m] = term[n] /\ Len(log[m]) >= i /\ log[m][i] = log[n][i]})
                                   /\ \E j \in i..Len(log[n]) : log[n][j].t = term[n] /\ Quorum({m \in N : term[m] = term[n] /\ Len(log[m]) >= j /\ log[m][j] = log[n][j]})))
   /\ (Bug = "confirm_before_shipped" \/ (IF Bug = "ignore_gaps" THEN \E p \in Mine(n) : p \in Pieces /\ p.from <= i /\ p.from + Len(p.body) > i ELSE Covered(n, i)))
   /\ acked' = acked \o SubSeq(log[n], Len(acked) + 1, i) /\ UNCHANGED <<term, log, role, sent, landed, next, id>>
Next == \/ \E n \in N : (\E t \in 1..MaxTerm : Elect(n, t)) \/ Append1(n) \/ Look(n) \/ Send(n) \/ (\E i \in 1..MaxId : Confirm(n, i)) \/ \E m \in N : Copy(n, m)
        \/ \E p \in sent : Land(p)
Spec == Init /\ [][Next]_vars
Holds(l, a) == Len(l) >= Len(a) /\ SubSeq(l, 1, Len(a)) = a
NothingLost == Holds(Restore, acked)                                   \* every voter's log gone, at any moment
RaftAgrees == \A n \in N : (role[n] = "leader" /\ \A m \in N : term[m] <= term[n]) => Holds(log[n], acked)
Never_LatePiece == ~(\E p, q \in Pieces : \E i, j \in 1..Len(landed) : landed[i] = p /\ landed[j] = q /\ i < j /\ p.term > q.term /\ acked # <<>>)
Never_Replaced == ~(\E p \in Pieces : \E q \in Pieces : q.term > p.term /\ q.from <= p.from /\ q.body[1] # p.body[1] /\ acked # <<>>)
=============================================================================
