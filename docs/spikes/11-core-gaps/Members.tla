------------------------------ MODULE Members -------------------------------
(* Adding, removing and replacing a voter. One change at a time, as a log entry
   that holds the new set of voters. A machine uses the newest set in its log, confirmed or not.
   A leader starts a change only when its own first entry and the last change are confirmed.
   A voter whose log disk is replaced by a blank one comes back under a NEW number, so
   the old number is removed and the new one added.

   Machines 1..N. Raft steps as in Voter.tla, without lying disks, and a leader that was
   cut off or restarted may stand again (Timeout). Entries are
   [tm, set]: set = {} for a normal entry. Machines outside First start blank.
   To keep the runs with five machines small, Leads limits who may stand for
   election, Moves limits which sets a change may pick, and Whole makes a leader send all it has. *)
EXTENDS Naturals, Sequences, FiniteSets
CONSTANTS N, First, Leads, Moves, Whole, MaxTerm, MaxLog, MaxChanges, MaxWipes, Bug
VARIABLES tm, vote, log, role, votes, match, com, done, changes, wipes
vars == <<tm, vote, log, role, votes, match, com, done, changes, wipes>>
M == 1..N
Zero == [k \in M |-> 0]
Init == /\ tm = Zero /\ vote = Zero /\ log = [n \in M |-> <<>>] /\ role = [n \in M |-> "f"] /\ votes = [n \in M |-> {}]
        /\ match = [n \in M |-> Zero] /\ com = Zero /\ done = <<>> /\ changes = 0 /\ wipes = 0
Sets(l, k) == {i \in 1..k : l[i].set # {}}
Top(S) == CHOOSE i \in S : \A j \in S : i >= j
SetAt(l, k) == IF Sets(l, k) = {} THEN First ELSE l[Top(Sets(l, k))].set
Voters(n) == SetAt(log[n], IF Bug = "set_used_when_confirmed" THEN com[n] ELSE Len(log[n]))
Most(s, all) == Cardinality(s \cap all) * 2 > Cardinality(all)
LastT(l) == IF l = <<>> THEN 0 ELSE l[Len(l)].tm
Min(a, b) == IF a < b THEN a ELSE b
Prefix(a, b) == Len(a) <= Len(b) /\ SubSeq(b, 1, Len(a)) = a
Timeout(n) == /\ n \in Leads /\ tm[n] < MaxTerm /\ n \in Voters(n)
              /\ tm' = [tm EXCEPT ![n] = @ + 1] /\ vote' = [vote EXCEPT ![n] = n]
              /\ role' = [role EXCEPT ![n] = "c"] /\ votes' = [votes EXCEPT ![n] = {n}]
              /\ UNCHANGED <<log, match, com, done, changes, wipes>>
Grant(n, c) == /\ n # c /\ role[c] = "c" /\ (tm[c] > tm[n] \/ (tm[c] = tm[n] /\ vote[n] = 0))
               /\ LastT(log[c]) > LastT(log[n]) \/ (LastT(log[c]) = LastT(log[n]) /\ Len(log[c]) >= Len(log[n]))
               /\ tm' = [tm EXCEPT ![n] = tm[c]] /\ vote' = [vote EXCEPT ![n] = c]
               /\ role' = [role EXCEPT ![n] = "f"] /\ votes' = [votes EXCEPT ![c] = @ \cup {n}, ![n] = {}]
               /\ match' = [match EXCEPT ![n] = Zero] /\ UNCHANGED <<log, com, done, changes, wipes>>
Win(n) == /\ role[n] = "c" /\ Most(votes[n], Voters(n)) /\ Len(log[n]) < MaxLog
          /\ role' = [role EXCEPT ![n] = "l"] /\ log' = [log EXCEPT ![n] = Append(@, [tm |-> tm[n], set |-> {}])]
          /\ match' = [match EXCEPT ![n] = [Zero EXCEPT ![n] = Len(log[n]) + 1]]
          /\ UNCHANGED <<tm, vote, votes, com, done, changes, wipes>>
Change(n) ==
   /\ role[n] = "l" /\ Len(log[n]) < MaxLog /\ changes < MaxChanges /\ changes' = changes + 1
   /\ Bug = "change_before_own_entry" \/ (com[n] > 0 /\ log[n][com[n]].tm = tm[n])
   /\ Bug = "two_changes_at_once" \/ \A i \in Sets(log[n], Len(log[n])) : i <= com[n]
   /\ LET now == Voters(n) IN \E new \in Moves :
        /\ new # {} /\ new # now
        /\ IF Bug = "swap_in_one_step" THEN Cardinality(new) = Cardinality(now) /\ Cardinality(new \ now) <= 2
           ELSE Cardinality(new \ now) + Cardinality(now \ new) = 1
        /\ log' = [log EXCEPT ![n] = Append(@, [tm |-> tm[n], set |-> new])]
   /\ match' = [match EXCEPT ![n][n] = Len(log[n]) + 1]
   /\ UNCHANGED <<tm, vote, role, votes, com, done, wipes>>
Copy(l, n) == /\ l # n /\ role[l] = "l" /\ tm[l] >= tm[n] /\ match[l][n] < Len(log[l])
              /\ \E k \in (IF Whole THEN Len(log[l]) ELSE match[l][n] + 1)..Len(log[l]) :
                   LET new == SubSeq(log[l], 1, k) IN
                   /\ log' = [log EXCEPT ![n] = IF Len(@) >= k /\ SubSeq(@, 1, k) = new THEN @ ELSE new]
                   /\ match' = [match EXCEPT ![n] = Zero, ![l][n] = k]
                   /\ com' = [com EXCEPT ![n] = IF Min(com[l], k) > @ THEN Min(com[l], k) ELSE @]
              /\ tm' = [tm EXCEPT ![n] = tm[l]] /\ vote' = [vote EXCEPT ![n] = IF tm[n] = tm[l] THEN @ ELSE 0]
              /\ role' = [role EXCEPT ![n] = "f"] /\ votes' = [votes EXCEPT ![n] = {}]
              /\ UNCHANGED <<done, changes, wipes>>
Confirm(l) == /\ role[l] = "l" /\ \E k \in (com[l] + 1)..Len(log[l]) :
                /\ log[l][k].tm = tm[l] /\ Most({n \in M : match[l][n] >= k}, Voters(l))
                /\ com' = [com EXCEPT ![l] = k] /\ done' = IF k > Len(done) THEN SubSeq(log[l], 1, k) ELSE done
              /\ UNCHANGED <<tm, vote, log, role, votes, match, changes, wipes>>
Wipe(n) ==                              \* a blank disk put in under the old number. The design forbids it
   /\ Bug = "blank_disk_keeps_number" /\ wipes < MaxWipes /\ wipes' = wipes + 1 /\ log[n] # <<>>
   /\ tm' = [tm EXCEPT ![n] = 0] /\ vote' = [vote EXCEPT ![n] = 0] /\ log' = [log EXCEPT ![n] = <<>>] /\ com' = [com EXCEPT ![n] = 0]
   /\ role' = [role EXCEPT ![n] = "f"] /\ votes' = [votes EXCEPT ![n] = {}] /\ match' = [match EXCEPT ![n] = Zero]
   /\ UNCHANGED <<done, changes>>
Next == \E n \in M : \/ Timeout(n) \/ Win(n) \/ Change(n) \/ Confirm(n) \/ Wipe(n)
                     \/ \E k \in M : Grant(n, k) \/ Copy(n, k)
Spec == Init /\ [][Next]_vars
Agreed(n) == com[n] > 0 /\ role[n] = "l" /\ log[n][com[n]].tm = tm[n]
NoLostEntry == \A n \in M : Agreed(n) => \/ Prefix(SubSeq(log[n], 1, com[n]), done) \/ Prefix(done, SubSeq(log[n], 1, com[n]))
LeaderHasAll ==                         \* a leader of a later term holds every confirmed entry
   \A n \in M : role[n] = "l" /\ done # <<>> /\ tm[n] >= LastT(done) => Prefix(done, log[n])
OneLeader == \A a, b \in M : role[a] = "l" /\ role[b] = "l" /\ tm[a] = tm[b] => a = b
Never_Replaced == ~(\E i, j \in 1..Len(done) : i < j /\ done[i].set # {} /\ done[j].set # {} /\ Cardinality(done[j].set) = Cardinality(First) /\ done[j].set # First)
Never_NewLeader == ~(Agreed(N))
=============================================================================
